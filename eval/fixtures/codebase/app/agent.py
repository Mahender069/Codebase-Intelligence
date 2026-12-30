from __future__ import annotations

MAX_RETRIEVAL_ROUNDS = 2
MAX_CONTEXT_CHUNKS = 5


def answer_with_evidence(question: str, search: object) -> tuple[str, list[str]]:
    hits = search(question, limit=MAX_CONTEXT_CHUNKS)
    if not hits:
        return "I don't have enough evidence to answer that.", []

    answer = hits[0].content
    citations = [f"{hit.path}:{hit.start_line}-{hit.end_line}" for hit in hits]
    return answer, citations


def can_retry_retrieval(round_number: int) -> bool:
    return round_number < MAX_RETRIEVAL_ROUNDS
