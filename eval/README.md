# Evaluation harness

## Fixture and dataset

`fixtures/codebase/` is a small, owned Python fixture describing an indexing and
retrieval pipeline. It is intentionally dependency-free. The JSONL dataset is
`datasets/starter.jsonl` and contains 40 questions:

| Type | Count |
|---|---:|
| Direct lookup | 10 |
| Explanation | 8 |
| Cross-file | 6 |
| Multi-hop | 6 |
| Unanswerable | 10 |

Each answerable question has one or more path/line evidence spans. Unanswerable
questions have no evidence. The validator checks the referenced files and line
bounds and rejects a question containing any of its evidence paths. Dataset
evidence, reference answers, and answerability labels are not included in API
requests; only the question and fixture repository identifier are submitted.

## Runner

Use Python 3.11 for the project environment. From the monorepo root, create a
virtual environment, install the API's development dependencies, and return to
the root to run the module:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
Set-Location apps\api
python -m pip install -e ".[dev]"
Set-Location ..\..
# In a second terminal, from the repository root:
$env:PYTHONPATH = (Resolve-Path apps\api).Path
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# In the first terminal, from the repository root:
python -m eval.run --config A --out eval\results\
```

The runner calls `GET /health`, indexes the fixture through
`POST /api/v1/evaluation/index-fixture`, and then sends each question to
`POST /api/v1/query` on `RAG_EVAL_API_URL` (default `http://localhost:8000`).
The index endpoint makes real Gemini document-embedding requests. Query handling
embeds the question, ranks fixture chunks by exact cosine similarity, and uses a
separate Gemini generation request with the five highest-ranked chunks as context.
The fixture index is in process memory and must be rebuilt after an API restart;
this Phase 1 path does not use PostgreSQL or pgvector.

Configuration A requires each response to include:

- `answer`: generated response text.
- `retrievedChunks`: non-empty ranked objects with `id`, `path`, `start_line`,
  `end_line`, `content`, and cosine `score`.
- `citations`: line-span objects resolved only against evidence actually sent to
  answer generation.
- `models`: embedding model, dimensions, and generation model identity.
- `usage`: input, output, and embedding-token observations plus estimated cost
  when the provider exposes usage and the corresponding prices are configured.
- `first_token_ms`: measured from the generation stream's first text event.

The query request contains only `query` and `repo_url`; none of the labels or
references are sent to the system. The runner refuses to write result files if
the API is unavailable, fails to index the fixture, returns malformed or empty
retrieval evidence, omits model identity, or omits `retrievedChunks`. An independent
Gemini judge runs after each answer and receives the reference answer, answerability
label, candidate answer, and retrieved evidence. Its 0-4 correctness score and claim
support assessments are recorded separately from retrieval. Gold answers, evidence
labels, and answerability are never sent to the query endpoint. Judge model, rubric,
settings, and measured usage are recorded in the results.

On a complete run, the selected output directory receives `baseline.json` and
`results.md`. Do not interpret missing observations as zero: a metric without
usable samples has `value: null`, a zero denominator, and an explicit sample
count. LLM answer correctness uses the rubric and judge settings recorded in the
JSON result. The harness does not claim that judge scores are ground truth.

## Metrics

- Recall@1/5/10, MRR and nDCG@10 use path equality plus overlapping line ranges.
  Their denominators are answerable questions with evidence; each question's
  evidence spans are the relevance set. These are deterministic.
- Citation accuracy is correct cited spans divided by all cited spans. It is
  unavailable when no citations were returned.
- Faithfulness is supported claims divided by claims with a boolean assessment.
  Claim assessments must be returned by a verifier; they are not inferred from
  retrieved text.
- Answer correctness is the mean 0-4 LLM-judge grade normalized to 0-1. The
  rubric, judge model, settings, and sample count are retained. The judge is not
  ground truth.
- Refusal accuracy uses the documented refusal phrase classifier to count
  expected refusals for unanswerable cases and answered cases for answerable
  questions, divided by all cases. This heuristic has not been validated against
  a live answer corpus and should not be treated as a calibrated classifier.
- End-to-end latency is measured by the runner. First-token latency, token usage,
  and estimated cost are reported only when supplied by the API/provider; missing
  token or price observations remain unavailable rather than being inferred.

## Configurations

Only configuration A is implemented: dense retrieval and size-based chunks.
Configurations B-F are reserved and return an explicit blocked status until
their phase is approved and implemented. The harness is kept separate from
retrieval and agent code so later adapters can be added without rewriting metric
calculation.
