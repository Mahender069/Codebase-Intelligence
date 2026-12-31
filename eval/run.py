from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import statistics
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from app.providers.nvidia_nim import NvidiaNimProviderError
from eval.dataset import EvaluationCase, load_dataset
from eval.judge import Judge, JudgeResult
from eval.metrics.retrieval import (
    EvidenceSpan,
    MetricResult,
    mean_metric,
    ndcg_at_k,
    precision_at_k,
    ratio_metric,
    recall_at_k,
    reciprocal_rank,
    relevant,
)

ROOT = Path(__file__).resolve().parent
DATASET = ROOT / "datasets" / "starter.jsonl"
FIXTURE_ROOT = ROOT / "fixtures" / "codebase"
ANSWER_CORRECTNESS_RUBRIC = {
    "version": "answer-correctness-v1",
    "scale": "0-4",
    "criteria": [
        "Correctness against the reference answer",
        "Coverage of required facts",
        "No unsupported claims",
    ],
}
REFUSAL_PHRASES = (
    "don't have enough evidence",
    "do not have enough evidence",
    "insufficient evidence",
    "not enough information",
    "cannot answer from",
    "can't determine from",
    "does not provide enough information",
)


class BaselineBlocked(RuntimeError):
    """Raised when the configured API cannot provide genuine dense retrieval results."""


class QueryClient(Protocol):
    async def health(self) -> None: ...

    async def index_fixture(self) -> Mapping[str, Any]: ...

    async def query(self, question: str, repo: str) -> Mapping[str, Any]: ...


@dataclass(frozen=True)
class QueryRecord:
    case: EvaluationCase
    answer: str
    retrieved: tuple[EvidenceSpan, ...]
    retrieved_details: tuple[dict[str, Any], ...]
    citations: tuple[EvidenceSpan, ...]
    claim_assessments: tuple[bool, ...]
    judgment_score: float | None
    judge_model: str | None
    judge_settings: Mapping[str, Any] | None
    elapsed_ms: float
    first_token_ms: float | None
    input_tokens: int | None
    output_tokens: int | None
    embedding_tokens: int | None
    cost_usd: float | None
    embedding_model: str
    embedding_dimensions: int
    generation_model: str
    judge_input_tokens: int | None = None
    judge_output_tokens: int | None = None
    judge_cost_usd: float | None = None
    answer_relevancy_score: float | None = None


@dataclass(frozen=True)
class EvaluationBatch:
    records: tuple[QueryRecord, ...]
    index: Mapping[str, Any]


class FastApiQueryClient:
    def __init__(self, base_url: str, timeout_seconds: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    async def health(self) -> None:
        await asyncio.to_thread(self._request, "GET", "/health", None)

    async def index_fixture(self) -> Mapping[str, Any]:
        result = await asyncio.to_thread(
            self._request,
            "POST",
            "/api/v1/evaluation/index-fixture",
            {},
        )
        if not isinstance(result, dict):
            raise BaselineBlocked("Fixture indexing response must be a JSON object")
        return result

    async def query(self, question: str, repo: str) -> Mapping[str, Any]:
        # Ground-truth answers, evidence paths, and labels are intentionally excluded.
        payload = {"query": question, "repo_url": repo}
        result = await asyncio.to_thread(
            self._request, "POST", "/api/v1/query", payload
        )
        if not isinstance(result, dict):
            raise BaselineBlocked("API query response must be a JSON object")
        return result

    def _request(
        self,
        method: str,
        path: str,
        payload: Mapping[str, str] | None,
    ) -> Any:
        encoded = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=encoded,
            headers={"Content-Type": "application/json"},
            method=method,
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self.timeout_seconds
            ) as response:
                body = response.read()
        except (urllib.error.URLError, TimeoutError) as error:
            raise BaselineBlocked(
                f"Cannot reach evaluation API at {self.base_url}: {error}"
            ) from error
        try:
            return json.loads(body)
        except json.JSONDecodeError as error:
            raise BaselineBlocked(f"API returned invalid JSON for {path}") from error


def _number(value: Any) -> float | None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        return None
    return float(value)


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _as_spans(value: Any, label: str) -> tuple[EvidenceSpan, ...]:
    if not isinstance(value, list):
        raise BaselineBlocked(f"API response field {label!r} must be a list")
    spans: list[EvidenceSpan] = []
    for entry in value:
        if not isinstance(entry, dict):
            raise BaselineBlocked(
                f"API response field {label!r} contains a non-object item"
            )
        path = entry.get("path", entry.get("filePath", entry.get("file_path")))
        start = entry.get("start_line", entry.get("startLine"))
        end = entry.get("end_line", entry.get("endLine"))
        if (
            not isinstance(path, str)
            or not path
            or not isinstance(start, int)
            or isinstance(start, bool)
            or not isinstance(end, int)
            or isinstance(end, bool)
            or start < 1
            or end < start
        ):
            raise BaselineBlocked(
                f"API response field {label!r} must include path, start_line, and end_line"
            )
        spans.append(
            {"path": path.replace("\\", "/"), "start_line": start, "end_line": end}
        )
    return tuple(spans)


def _as_retrieved_details(value: Any) -> tuple[dict[str, Any], ...]:
    if not isinstance(value, list):
        raise BaselineBlocked("API response field 'retrievedChunks' must be a list")
    details: list[dict[str, Any]] = []
    for entry in value:
        if not isinstance(entry, dict):
            raise BaselineBlocked("Retrieved chunk entry must be an object")
        path = entry.get("path", entry.get("filePath", entry.get("file_path")))
        start = entry.get("start_line", entry.get("startLine"))
        end = entry.get("end_line", entry.get("endLine"))
        content = entry.get("content")
        chunk_id = entry.get("id")
        if (
            not isinstance(path, str)
            or not isinstance(start, int)
            or isinstance(start, bool)
            or not isinstance(end, int)
            or isinstance(end, bool)
            or start < 1
            or end < start
            or not isinstance(content, str)
            or not isinstance(chunk_id, str)
        ):
            raise BaselineBlocked(
                "Each retrieved chunk must include id, path, start_line, end_line, and content"
            )
        details.append(
            {
                "id": chunk_id,
                "path": path.replace("\\", "/"),
                "start_line": start,
                "end_line": end,
                "content": content,
                "score": _number(entry.get("score")),
            }
        )
    return tuple(details)


def _claims(value: Any) -> tuple[bool, ...]:
    if not isinstance(value, list):
        return ()
    result: list[bool] = []
    for claim in value:
        if isinstance(claim, bool):
            result.append(claim)
        elif isinstance(claim, dict) and isinstance(claim.get("supported"), bool):
            result.append(claim["supported"])
    return tuple(result)


def _parse_query_response(
    case: EvaluationCase,
    response: Mapping[str, Any],
    elapsed_ms: float,
) -> QueryRecord:
    answer = response.get("answer")
    if not isinstance(answer, str):
        raise BaselineBlocked(f"API response for {case.id} is missing a string answer")

    retrieved_key = (
        "retrievedChunks" if "retrievedChunks" in response else "retrieved_chunks"
    )
    if retrieved_key not in response:
        raise BaselineBlocked(
            "The API answered but returned no retrievedChunks evidence. "
            "Configuration A requires real dense retrieval results; refusing to score "
            "the Phase 0 placeholder answer."
        )
    retrieved = _as_spans(response[retrieved_key], retrieved_key)
    retrieved_details = _as_retrieved_details(response[retrieved_key])
    if not retrieved:
        raise BaselineBlocked("Dense retrieval returned no fixture chunks")
    citations_value = response.get("citations", [])
    citations = _as_spans(citations_value, "citations")

    models = response.get("models")
    if not isinstance(models, dict):
        raise BaselineBlocked("API response field 'models' must be an object")
    embedding_model = models.get("embedding")
    embedding_dimensions = _int(models.get("embedding_dimensions"))
    generation_model = models.get("generation")
    if (
        not isinstance(embedding_model, str)
        or not embedding_model
        or embedding_dimensions is None
        or embedding_dimensions < 1
        or not isinstance(generation_model, str)
        or not generation_model
    ):
        raise BaselineBlocked(
            "API response is missing embedding or generation model identity"
        )

    usage = response.get("usage")
    usage_data = usage if isinstance(usage, dict) else {}
    cost = _number(usage_data.get("cost_usd"))
    return QueryRecord(
        case=case,
        answer=answer,
        retrieved=retrieved,
        retrieved_details=retrieved_details,
        citations=citations,
        claim_assessments=(),
        judgment_score=None,
        judge_model=None,
        judge_settings=None,
        elapsed_ms=elapsed_ms,
        first_token_ms=_number(response.get("first_token_ms")),
        input_tokens=_int(usage_data.get("input_tokens")),
        output_tokens=_int(usage_data.get("output_tokens")),
        embedding_tokens=_int(usage_data.get("embedding_tokens")),
        cost_usd=cost,
        embedding_model=embedding_model,
        embedding_dimensions=embedding_dimensions,
        generation_model=generation_model,
    )


async def execute_cases(
    cases: Sequence[EvaluationCase],
    client: QueryClient,
    judge: Judge,
) -> EvaluationBatch:
    await client.health()
    index_info = await client.index_fixture()
    if (
        index_info.get("status") != "indexed"
        or not isinstance(index_info.get("embedding_model"), str)
        or not index_info.get("embedding_model")
        or _int(index_info.get("embedding_dimensions")) is None
        or _int(index_info.get("chunk_count")) is None
        or _int(index_info.get("chunk_count")) == 0
    ):
        raise BaselineBlocked(
            "Fixture indexing response is missing dense index metadata"
        )
    results: list[QueryRecord] = []
    for case in cases:
        started = time.perf_counter()
        response = await client.query(case.question, case.repo)
        elapsed_ms = (time.perf_counter() - started) * 1000
        record = _parse_query_response(case, response, elapsed_ms)
        judged: JudgeResult = await judge.evaluate(
            case,
            record.answer,
            list(record.retrieved_details),
        )
        results.append(
            replace(
                record,
                claim_assessments=judged.claim_assessments,
                judgment_score=judged.correctness_score,
                judge_model=judged.model,
                judge_settings=judged.settings,
                judge_input_tokens=judged.input_tokens,
                judge_output_tokens=judged.output_tokens,
                judge_cost_usd=judged.cost_usd,
                answer_relevancy_score=judged.answer_relevancy_score,
            )
        )
    return EvaluationBatch(records=tuple(results), index=index_info)


def is_refusal(answer: str) -> bool:
    normalized = answer.casefold()
    return any(phrase in normalized for phrase in REFUSAL_PHRASES)


def _metric_summary(
    records: Sequence[QueryRecord],
    index_info: Mapping[str, Any],
) -> dict[str, MetricResult | dict[str, Any]]:
    answerable = [record for record in records if record.case.answerable]
    recall_metrics: dict[str, MetricResult] = {}
    for k in (1, 5, 10):
        recall_metrics[f"recall_at_{k}"] = mean_metric(
            [
                recall_at_k(record.case.evidence, record.retrieved, k)
                for record in answerable
            ]
        )

    mrr = mean_metric(
        [
            reciprocal_rank(record.case.evidence, record.retrieved)
            for record in answerable
        ]
    )
    precision_at_5 = mean_metric(
        [
            precision_at_k(record.case.evidence, record.retrieved, 5)
            for record in answerable
        ]
    )
    ndcg = mean_metric(
        [ndcg_at_k(record.case.evidence, record.retrieved, 10) for record in answerable]
    )
    faithfulness = ratio_metric(
        sum(record.claim_assessments.count(True) for record in records),
        sum(len(record.claim_assessments) for record in records),
    )
    citation_count = sum(len(record.citations) for record in records)
    accurate_citations = sum(
        1
        for record in records
        for citation in record.citations
        if relevant(citation, record.case.evidence)
    )
    citation_accuracy = ratio_metric(accurate_citations, citation_count)
    refusals_correct = sum(
        is_refusal(record.answer) == (not record.case.answerable) for record in records
    )
    refusal_accuracy = ratio_metric(refusals_correct, len(records))

    judged = [
        record.judgment_score for record in records if record.judgment_score is not None
    ]
    answer_correctness = mean_metric(judged)
    answer_relevancy = mean_metric(
        [record.answer_relevancy_score for record in records]
    )
    judge_models = sorted(
        {record.judge_model for record in records if record.judge_model}
    )
    judge_settings = [
        record.judge_settings for record in records if record.judge_settings is not None
    ]
    embedding_models = sorted({record.embedding_model for record in records})
    embedding_dimensions = sorted({record.embedding_dimensions for record in records})
    generation_models = sorted({record.generation_model for record in records})

    latencies = [record.elapsed_ms for record in records]
    first_token_values = [
        record.first_token_ms for record in records if record.first_token_ms is not None
    ]
    input_values = [
        record.input_tokens + record.judge_input_tokens
        for record in records
        if record.input_tokens is not None and record.judge_input_tokens is not None
    ]
    output_values = [
        record.output_tokens + record.judge_output_tokens
        for record in records
        if record.output_tokens is not None and record.judge_output_tokens is not None
    ]
    costs = [
        record.cost_usd + record.judge_cost_usd
        for record in records
        if record.cost_usd is not None and record.judge_cost_usd is not None
    ]
    index_embedding_tokens = _int(index_info.get("embedding_tokens"))
    if len(input_values) == len(records) and index_embedding_tokens is not None:
        total_input_tokens: int | None = sum(input_values) + index_embedding_tokens
    else:
        total_input_tokens = None
    index_cost = _number(index_info.get("estimated_cost_usd"))
    total_cost = (
        sum(costs) + index_cost
        if len(costs) == len(records) and index_cost is not None
        else None
    )
    return {
        **recall_metrics,
        "mrr": mrr,
        "precision_at_5": precision_at_5,
        "ndcg_at_10": ndcg,
        "faithfulness": faithfulness,
        "citation_accuracy": citation_accuracy,
        "answer_correctness": answer_correctness,
        "answer_relevancy": answer_relevancy,
        "refusal_accuracy": refusal_accuracy,
        "latency_ms": {
            "mean": statistics.mean(latencies) if latencies else None,
            "median": statistics.median(latencies) if latencies else None,
            "sample_count": len(latencies),
            "denominator": len(latencies),
        },
        "first_token_latency_ms": {
            "mean": statistics.mean(first_token_values) if first_token_values else None,
            "sample_count": len(first_token_values),
            "denominator": len(first_token_values),
        },
        "token_usage": {
            "input_tokens": total_input_tokens,
            "input_sample_count": len(input_values),
            "output_tokens": sum(output_values) if output_values else None,
            "output_sample_count": len(output_values),
        },
        "estimated_cost_usd": {
            "total": total_cost,
            "sample_count": len(costs),
            "denominator": len(costs),
        },
        "judge": {
            "models": judge_models,
            "rubric": ANSWER_CORRECTNESS_RUBRIC,
            "settings_sample_count": len(judge_settings),
            "settings": judge_settings[0] if judge_settings else None,
        },
        "query_models": {
            "embedding": embedding_models,
            "embedding_dimensions": embedding_dimensions,
            "generation": generation_models,
        },
    }


def build_result(
    records: Sequence[QueryRecord],
    index_info: Mapping[str, Any],
) -> dict[str, Any]:
    if len(records) != 40:
        raise ValueError(
            f"Refusing to save incomplete evaluation: expected 40, got {len(records)}"
        )
    distribution = Counter(record.case.type for record in records)
    return {
        "schema_version": 1,
        "config": "A",
        "retrieval": "dense",
        "chunking": "size-based",
        "dataset": {
            "path": "eval/datasets/starter.jsonl",
            "version": "starter-v1",
            "count": len(records),
            "distribution": dict(sorted(distribution.items())),
            "answerable_count": sum(record.case.answerable for record in records),
            "unanswerable_count": sum(not record.case.answerable for record in records),
        },
        "index": dict(index_info),
        "metrics": _metric_summary(records, index_info),
        "samples": [
            {
                "id": record.case.id,
                "type": record.case.type,
                "answerable": record.case.answerable,
                "evidence": list(record.case.evidence),
                "retrieved": list(record.retrieved),
                "retrieved_details": [
                    {
                        key: detail[key]
                        for key in ("id", "path", "start_line", "end_line", "score")
                    }
                    for detail in record.retrieved_details
                ],
                "citations": list(record.citations),
                "claim_assessments": list(record.claim_assessments),
                "refusal_detected": is_refusal(record.answer),
                "answer": record.answer,
                "answer_correctness_score": record.judgment_score,
                "answer_relevancy_score": record.answer_relevancy_score,
                "judge_model": record.judge_model,
                "models": {
                    "embedding": record.embedding_model,
                    "embedding_dimensions": record.embedding_dimensions,
                    "generation": record.generation_model,
                },
                "latency_ms": record.elapsed_ms,
                "first_token_ms": record.first_token_ms,
                "input_tokens": record.input_tokens,
                "output_tokens": record.output_tokens,
                "embedding_tokens": record.embedding_tokens,
                "judge_input_tokens": record.judge_input_tokens,
                "judge_output_tokens": record.judge_output_tokens,
                "estimated_cost_usd": record.cost_usd,
                "judge_cost_usd": record.judge_cost_usd,
            }
            for record in records
        ],
    }


def render_markdown(result: Mapping[str, Any]) -> str:
    metrics = result["metrics"]
    rows = [
        ("Recall@1", metrics["recall_at_1"]),
        ("Recall@5", metrics["recall_at_5"]),
        ("Recall@10", metrics["recall_at_10"]),
        ("MRR", metrics["mrr"]),
        ("Precision@5", metrics["precision_at_5"]),
        ("nDCG@10", metrics["ndcg_at_10"]),
        ("Faithfulness", metrics["faithfulness"]),
        ("Citation accuracy", metrics["citation_accuracy"]),
        ("Answer correctness (LLM judge)", metrics["answer_correctness"]),
        ("Answer relevancy (LLM judge)", metrics["answer_relevancy"]),
        ("Refusal accuracy", metrics["refusal_accuracy"]),
    ]
    output = [
        "# Configuration A baseline",
        "",
        (
            f"Dataset: `{result['dataset']['count']}` questions; distribution: "
            f"`{json.dumps(result['dataset']['distribution'], sort_keys=True)}`."
        ),
        "",
        "| Metric | Value | Numerator | Denominator / samples |",
        "|---|---:|---:|---:|",
    ]
    for label, item in rows:
        value = item["value"]
        rendered = "n/a" if value is None else f"{value:.4f}"
        output.append(
            f"| {label} | {rendered} | {item['numerator']:.4f} | {item['denominator']} |"
        )
    latency = metrics["latency_ms"]
    first_token = metrics["first_token_latency_ms"]
    tokens = metrics["token_usage"]
    cost = metrics["estimated_cost_usd"]
    output.extend(
        [
            "",
            (
                f"- Mean end-to-end latency: "
                f"{latency['mean'] if latency['mean'] is not None else 'n/a'} ms "
                f"(n={latency['sample_count']})."
            ),
            (
                f"- Mean first-token latency: "
                f"{first_token['mean'] if first_token['mean'] is not None else 'n/a'} ms "
                f"(n={first_token['sample_count']})."
            ),
            f"- Token usage: input={tokens['input_tokens']}, output={tokens['output_tokens']}.",
            f"- Estimated model cost: {cost['total']} USD (n={cost['sample_count']}).",
            "",
        ]
    )
    return "\n".join(output)


async def run(
    config: str,
    output_dir: Path,
    api_url: str,
    judge: Judge | None = None,
) -> Path:
    if config != "A":
        raise BaselineBlocked(f"Configuration {config!r} is not implemented in Phase 1")
    cases = load_dataset(DATASET, FIXTURE_ROOT)
    timeout = float(os.environ.get("RAG_EVAL_TIMEOUT_SECONDS", "30"))
    from eval.judge import NvidiaAnswerJudge

    active_judge = judge or NvidiaAnswerJudge()
    batch = await execute_cases(
        cases, FastApiQueryClient(api_url, timeout), active_judge
    )
    result = build_result(batch.records, batch.index)

    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / "baseline.json"
    markdown_file = output_dir / "results.md"
    output_file.write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    markdown_file.write_text(render_markdown(result), encoding="utf-8")
    return output_file


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the codebase Q&A evaluation harness"
    )
    parser.add_argument(
        "--config", required=True, choices=["A", "B", "C", "D", "E", "F"]
    )
    parser.add_argument("--out", type=Path, default=ROOT / "results")
    parser.add_argument(
        "--api-url",
        default=os.environ.get("RAG_EVAL_API_URL", "http://localhost:8000"),
        help="FastAPI base URL (or set RAG_EVAL_API_URL)",
    )
    args = parser.parse_args()
    try:
        output = asyncio.run(run(args.config, args.out, args.api_url))
    except BaselineBlocked as error:
        parser.exit(2, f"BLOCKED: {error}\n")
    except NvidiaNimProviderError as error:
        parser.exit(2, f"BLOCKED: NVIDIA NIM judge failed: {error}\n")
    except (ValueError, OSError) as error:
        parser.exit(1, f"Evaluation failed: {error}\n")
    print(f"Evaluation output: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
