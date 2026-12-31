from __future__ import annotations

import re

from sqlalchemy import text
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.retrieval.types import RetrievalFilters, RetrievalHit

_FILTERS = """
    repository_id = :repository_id
    AND tenant_id = :tenant_id
    AND (CAST(:language AS text) IS NULL OR language = CAST(:language AS text))
    AND (
        CAST(:path_prefix AS text) IS NULL
        OR file_path = CAST(:path_prefix AS text)
        OR left(file_path, length(CAST(:path_prefix AS text)) + 1)
           = CAST(:path_prefix AS text) || '/'
    )
    AND (CAST(:source_type AS text) IS NULL OR source_type = CAST(:source_type AS text))
"""

_SPARSE_QUERY = text(
    f"""
    SELECT id::text AS id, file_path, content, source_type, language, start_line, end_line, symbol,
           ts_rank_cd(to_tsvector('simple', content), plainto_tsquery('simple', :query))
           + CASE
               WHEN CAST(:identifier_pattern AS text) IS NOT NULL
                    AND content ILIKE CAST(:identifier_pattern AS text)
               THEN 1.0
               ELSE 0.0
             END AS score
    FROM chunks
    WHERE {_FILTERS}
      AND (
          to_tsvector('simple', content) @@ plainto_tsquery('simple', :query)
          OR (
              CAST(:identifier_pattern AS text) IS NOT NULL
              AND content ILIKE CAST(:identifier_pattern AS text)
          )
      )
    ORDER BY score DESC, file_path ASC, start_line ASC NULLS LAST, id ASC
    LIMIT :limit
    """
)

_DENSE_QUERY = """
    SELECT id::text AS id, file_path, content, source_type, language, start_line, end_line, symbol,
           1.0 - ({embedding_expression} <=> CAST(:query_vector AS {vector_cast})) AS score
    FROM chunks
    WHERE {_FILTERS}
      AND embedding IS NOT NULL
      AND embedding_model = :embedding_model
      AND embedding_dimensions = :embedding_dimensions
      {dimension_index_filter}
    ORDER BY {embedding_expression} <=> CAST(:query_vector AS {vector_cast}) ASC,
             file_path ASC, start_line ASC NULLS LAST, id ASC
    LIMIT :limit
    """
_INDEXED_VECTOR_TYPES = {
    768: ("embedding::vector(768)", "vector(768)"),
    896: ("embedding::vector(896)", "vector(896)"),
    1024: ("embedding::vector(1024)", "vector(1024)"),
}
_IDENTIFIER_TOKEN = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
_FALLBACK_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "did",
    "do",
    "does",
    "for",
    "from",
    "how",
    "in",
    "is",
    "it",
    "of",
    "on",
    "reach",
    "reaches",
    "the",
    "this",
    "to",
    "use",
    "used",
    "uses",
    "using",
    "was",
    "were",
    "what",
    "when",
    "where",
    "why",
    "with",
}


def _fallback_terms(query: str) -> list[str]:
    terms: list[str] = []
    for token in _IDENTIFIER_TOKEN.findall(query):
        value = token.lower()
        if len(value) < 3 or value in _FALLBACK_STOPWORDS or value in terms:
            continue
        terms.append(value)
        if len(terms) >= 8:
            break
    return terms


def _parameters(
    *,
    repository_id: str,
    tenant_id: str,
    filters: RetrievalFilters,
    limit: int,
) -> dict[str, object]:
    return {
        "repository_id": repository_id,
        "tenant_id": tenant_id,
        "language": filters.language,
        "path_prefix": filters.path_prefix,
        "source_type": filters.source_type,
        "limit": limit,
    }


def _hit(row: Row[tuple[object, ...]], channel: str) -> RetrievalHit:
    mapping = row._mapping
    return RetrievalHit(
        id=str(mapping["id"]),
        path=str(mapping["file_path"]),
        content=str(mapping["content"]),
        source_type=str(mapping["source_type"]),
        language=mapping["language"],
        start_line=mapping["start_line"],
        end_line=mapping["end_line"],
        symbol=mapping["symbol"],
        score=float(mapping["score"] or 0.0),
        channels=(channel,),
    )


async def search_sparse(
    session: AsyncSession,
    *,
    query: str,
    repository_id: str,
    tenant_id: str,
    filters: RetrievalFilters,
    limit: int,
) -> list[RetrievalHit]:
    tokens = _IDENTIFIER_TOKEN.findall(query)
    identifier = tokens[0] if len(tokens) == 1 else None
    parameters = _parameters(
        repository_id=repository_id,
        tenant_id=tenant_id,
        filters=filters,
        limit=limit,
    )
    parameters.update(
        {
            "query": query,
            "identifier_pattern": f"%{identifier}%" if identifier is not None else None,
        }
    )
    result = await session.execute(_SPARSE_QUERY, parameters)
    hits = [_hit(row, "sparse") for row in result]
    if hits:
        return hits
    return await _search_sparse_substrings(
        session,
        query=query,
        repository_id=repository_id,
        tenant_id=tenant_id,
        filters=filters,
        limit=limit,
    )


async def _search_sparse_substrings(
    session: AsyncSession,
    *,
    query: str,
    repository_id: str,
    tenant_id: str,
    filters: RetrievalFilters,
    limit: int,
) -> list[RetrievalHit]:
    terms = _fallback_terms(query)
    if not terms:
        return []
    clauses = " OR ".join(f"content ILIKE :term_{index}" for index in range(len(terms)))
    score = " + ".join(
        f"CASE WHEN content ILIKE :term_{index} THEN 1 ELSE 0 END" for index in range(len(terms))
    )
    statement = text(
        f"""
        SELECT id::text AS id, file_path, content, source_type, language, start_line,
               end_line, symbol, ({score}) AS score
        FROM chunks
        WHERE {_FILTERS}
          AND ({clauses})
        ORDER BY score DESC, file_path ASC, start_line ASC NULLS LAST, id ASC
        LIMIT :limit
        """
    )
    parameters = _parameters(
        repository_id=repository_id,
        tenant_id=tenant_id,
        filters=filters,
        limit=limit,
    )
    parameters.update({f"term_{index}": f"%{term}%" for index, term in enumerate(terms)})
    result = await session.execute(statement, parameters)
    return [_hit(row, "sparse") for row in result]


async def search_dense(
    session: AsyncSession,
    *,
    query_vector: list[float],
    embedding_model: str,
    repository_id: str,
    tenant_id: str,
    filters: RetrievalFilters,
    limit: int,
) -> list[RetrievalHit]:
    parameters = _parameters(
        repository_id=repository_id,
        tenant_id=tenant_id,
        filters=filters,
        limit=limit,
    )
    parameters.update(
        {
            "query_vector": "[" + ",".join(repr(value) for value in query_vector) + "]",
            "embedding_model": embedding_model,
            "embedding_dimensions": len(query_vector),
        }
    )
    dimension = len(query_vector)
    index_types = _INDEXED_VECTOR_TYPES.get(dimension)
    if index_types is None:
        embedding_expression, vector_cast = "embedding", "vector"
        dimension_index_filter = ""
    else:
        embedding_expression, vector_cast = index_types
        dimension_index_filter = f"AND embedding_dimensions = {dimension}"
    query = text(
        _DENSE_QUERY.format(
            _FILTERS=_FILTERS,
            dimension_index_filter=dimension_index_filter,
            embedding_expression=embedding_expression,
            vector_cast=vector_cast,
        )
    )
    result = await session.execute(query, parameters)
    return [_hit(row, "dense") for row in result]
