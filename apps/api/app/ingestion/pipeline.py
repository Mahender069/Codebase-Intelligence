from __future__ import annotations

import hashlib
import io
import os
import re
import stat
import zipfile
from bisect import bisect_right
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from tree_sitter import Tree
from tree_sitter_language_pack import get_parser

from app.ingestion.graph import ExtractedEdge, ExtractedSymbol, extract_graph

SUPPORTED_LANGUAGES = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
}
IGNORED_DIRECTORIES = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "vendor",
    "dist",
    "build",
    "coverage",
    "__pycache__",
    ".next",
    "generated",
}
IGNORED_NAMES = {
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "poetry.lock",
    "pipfile.lock",
    "uv.lock",
    "cargo.lock",
}
MAX_SOURCE_FILE_BYTES = 1_000_000
MAX_ARCHIVE_BYTES = 100_000_000
MAX_ARCHIVE_FILES = 10_000
MAX_CHUNK_LINES = 120
CHUNK_OVERLAP_LINES = 20
SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}\b"),
    re.compile(
        r"(?i)\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)"
        r"\b\s*[:=]\s*['\"][A-Za-z0-9_./+=-]{16,}['\"]"
    ),
)
SYMBOL_DECLARATION_PATTERN = re.compile(
    r"^[ \t]*(?:(?:export|default|declare|abstract|async)[ \t]+)*"
    r"(?:function|class|interface|enum|type|def)[ \t]+([\w$]+)"
)


@dataclass(frozen=True)
class SourceFile:
    path: str
    content: str


@dataclass(frozen=True)
class Chunk:
    path: str
    language: str
    start_line: int
    end_line: int
    content: str
    content_hash: str
    source_hash: str
    symbol: str | None
    parser: str
    chunker: str


@dataclass(frozen=True)
class IngestionResult:
    chunks: tuple[Chunk, ...]
    files: tuple[IngestedFile, ...]
    files_seen: int
    files_indexed: int
    files_unchanged: int
    files_skipped: int
    skip_reasons: tuple[tuple[str, int], ...]
    graph_symbols: tuple[ExtractedSymbol, ...] = ()
    graph_edges: tuple[ExtractedEdge, ...] = ()
    graph_truncated_files: int = 0


@dataclass(frozen=True)
class IngestedFile:
    path: str
    content_hash: str
    status: str
    skip_reason: str | None = None


def _safe_relative_path(value: str) -> str | None:
    path = PurePosixPath(value.replace("\\", "/"))
    if path.is_absolute() or not path.parts:
        return None
    if any(part in {"", ".", ".."} for part in path.parts):
        return None
    if ":" in path.parts[0] or "\x00" in value:
        return None
    return path.as_posix()


def _ignored_path(path: str) -> bool:
    normalized = PurePosixPath(path)
    if any(part.casefold() in IGNORED_DIRECTORIES for part in normalized.parts[:-1]):
        return True
    name = normalized.name.casefold()
    suffix = normalized.suffix.casefold()
    if name in IGNORED_NAMES or name.endswith(
        (".d.ts", ".min.js", ".min.jsx", ".min.ts", ".min.tsx", ".generated.ts")
    ):
        return True
    if suffix in {".lock", ".map", ".d.ts", ".pyc"}:
        return True
    return suffix not in SUPPORTED_LANGUAGES


def _contains_secret(content: str) -> bool:
    return any(pattern.search(content) for pattern in SECRET_PATTERNS)


def _node_symbol(declaration: str) -> str | None:
    match = SYMBOL_DECLARATION_PATTERN.match(declaration)
    return match.group(1)[:160] if match else None


def _node_chunks(
    source: str,
    language: str,
    *,
    tree: Tree | None = None,
) -> list[tuple[int, int, str | None, str, str]]:
    source_bytes = source.encode("utf-8")
    if tree is None:
        parser = get_parser(language)
        tree = parser.parse(source_bytes)
    root = tree.root_node
    lines = source.splitlines()
    line_starts = [0, *(index + 1 for index, value in enumerate(source_bytes) if value == 10)]
    if root.has_error:
        return _sliding_chunks(lines, "syntax_error_fallback")

    nodes = list(root.named_children)
    if not nodes:
        return _sliding_chunks(lines, "empty_ast_fallback")

    spans: list[tuple[int, int, str | None, str, str]] = []
    pending_start: int | None = None
    pending_end = 0
    pending_symbol: str | None = None

    def flush_pending() -> None:
        nonlocal pending_start, pending_symbol
        if pending_start is None:
            return
        spans.append(
            (
                pending_start,
                pending_end,
                pending_symbol,
                "\n".join(lines[pending_start:pending_end]),
                "ast-v1",
            )
        )
        pending_start = None
        pending_symbol = None

    for node in nodes:
        start_byte = node.start_byte
        end_byte = node.end_byte
        start = bisect_right(line_starts, start_byte) - 1
        end_row = bisect_right(line_starts, end_byte) - 1
        end = end_row + (1 if end_byte > line_starts[end_row] else 0)
        end = min(max(end, start + 1), len(lines))
        node_lines = end - start
        symbol = _node_symbol(lines[start]) if start < len(lines) else None
        if node_lines > MAX_CHUNK_LINES:
            flush_pending()
            spans.extend(
                (chunk_start, chunk_end, symbol, content, chunker)
                for chunk_start, chunk_end, _symbol, content, chunker in _sliding_chunks(
                    lines[start:end], "oversized_ast_node_fallback", offset=start
                )
            )
            continue

        if pending_start is None:
            pending_start = start
            pending_end = end
            pending_symbol = symbol
        elif end - pending_start <= MAX_CHUNK_LINES:
            pending_end = end
            pending_symbol = None
        else:
            flush_pending()
            pending_start = start
            pending_end = end
            pending_symbol = symbol

    flush_pending()
    return spans


def _sliding_chunks(
    lines: list[str],
    reason: str,
    *,
    offset: int = 0,
) -> list[tuple[int, int, str | None, str, str]]:
    chunks: list[tuple[int, int, str | None, str, str]] = []
    start = 0
    while start < len(lines):
        end = min(start + MAX_CHUNK_LINES, len(lines))
        text = "\n".join(lines[start:end])
        if text.strip():
            chunks.append((offset + start, offset + end, None, text, f"sliding-window-v1:{reason}"))
        if end == len(lines):
            break
        start = end - CHUNK_OVERLAP_LINES
    return chunks


def _build_chunks(
    path: str,
    content: str,
    source_hash: str,
) -> tuple[list[Chunk], tuple[ExtractedSymbol, ...], tuple[ExtractedEdge, ...], bool]:
    extension = Path(path).suffix.casefold()
    language = SUPPORTED_LANGUAGES[extension]
    tree_sitter_parser = get_parser(language)
    tree = tree_sitter_parser.parse(content.encode("utf-8"))
    spans = _node_chunks(content, language, tree=tree)
    source_lines = content.splitlines()
    result: list[Chunk] = []
    for start, end, symbol, text, chunker in spans:
        trimmed = text.strip()
        if not trimmed:
            continue
        start_line = max(start + 1, 1)
        end_line = max(min(end, len(source_lines)), start_line)
        digest = hashlib.sha256(trimmed.encode("utf-8")).hexdigest()
        parser = f"tree-sitter-{language}"
        result.append(
            Chunk(
                path=path,
                language=language,
                start_line=start_line,
                end_line=end_line,
                content=trimmed,
                content_hash=digest,
                source_hash=source_hash,
                symbol=symbol,
                parser=parser,
                chunker=chunker,
            )
        )
    graph = extract_graph(path, content, language, tree=tree)
    return result, graph.symbols, graph.edges, graph.truncated


def _process_files(
    files: Iterable[SourceFile],
    known_file_hashes: Mapping[str, str] | None = None,
) -> IngestionResult:
    chunks: list[Chunk] = []
    graph_symbols: list[ExtractedSymbol] = []
    graph_edges: list[ExtractedEdge] = []
    graph_truncated_files = 0
    ingested_files: list[IngestedFile] = []
    seen = 0
    indexed = 0
    unchanged = 0
    skipped: dict[str, int] = {}
    seen_paths: set[str] = set()
    for source_file in files:
        seen += 1
        path = _safe_relative_path(source_file.path)
        if path is None:
            skipped["unsafe_path"] = skipped.get("unsafe_path", 0) + 1
            continue
        if len(path) > 512:
            skipped["path_too_long"] = skipped.get("path_too_long", 0) + 1
            continue
        source_hash = hashlib.sha256(source_file.content.encode("utf-8")).hexdigest()
        if path in seen_paths:
            skipped["duplicate_path"] = skipped.get("duplicate_path", 0) + 1
            ingested_files.append(IngestedFile(path, source_hash, "excluded", "duplicate_path"))
            continue
        seen_paths.add(path)
        if _ignored_path(path):
            skipped["ignored_path_or_language"] = skipped.get("ignored_path_or_language", 0) + 1
            ingested_files.append(
                IngestedFile(path, source_hash, "excluded", "ignored_path_or_language")
            )
            continue
        raw = source_file.content.encode("utf-8")
        if len(raw) > MAX_SOURCE_FILE_BYTES:
            skipped["file_too_large"] = skipped.get("file_too_large", 0) + 1
            ingested_files.append(IngestedFile(path, source_hash, "excluded", "file_too_large"))
            continue
        if b"\x00" in raw:
            skipped["binary_file"] = skipped.get("binary_file", 0) + 1
            ingested_files.append(IngestedFile(path, source_hash, "excluded", "binary_file"))
            continue
        if _contains_secret(source_file.content):
            skipped["secret_detected"] = skipped.get("secret_detected", 0) + 1
            ingested_files.append(IngestedFile(path, source_hash, "excluded", "secret_detected"))
            continue
        if known_file_hashes is not None and known_file_hashes.get(path) == source_hash:
            unchanged += 1
            ingested_files.append(IngestedFile(path, source_hash, "unchanged"))
            continue
        file_chunks, file_symbols, file_edges, graph_truncated = _build_chunks(
            path, source_file.content, source_hash
        )
        if file_chunks:
            graph_symbols.extend(file_symbols)
            graph_edges.extend(file_edges)
            graph_truncated_files += int(graph_truncated)
            indexed += 1
            chunks.extend(file_chunks)
            ingested_files.append(IngestedFile(path, source_hash, "indexed"))
        else:
            skipped["empty_source"] = skipped.get("empty_source", 0) + 1
            ingested_files.append(IngestedFile(path, source_hash, "excluded", "empty_source"))
    return IngestionResult(
        chunks=tuple(chunks),
        files=tuple(ingested_files),
        files_seen=seen,
        files_indexed=indexed,
        files_unchanged=unchanged,
        files_skipped=sum(skipped.values()),
        skip_reasons=tuple(sorted(skipped.items())),
        graph_symbols=tuple(graph_symbols),
        graph_edges=tuple(graph_edges),
        graph_truncated_files=graph_truncated_files,
    )


def ingest_directory(
    root: Path,
    known_file_hashes: Mapping[str, str] | None = None,
) -> IngestionResult:
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Ingestion source must be a directory")

    def files() -> Iterable[SourceFile]:
        for directory, subdirectories, filenames in os.walk(root, followlinks=False):
            current = Path(directory)
            subdirectories[:] = [
                name
                for name in sorted(subdirectories)
                if name.casefold() not in IGNORED_DIRECTORIES and not (current / name).is_symlink()
            ]
            for name in sorted(filenames):
                path = current / name
                relative = path.relative_to(root).as_posix()
                try:
                    mode = path.lstat().st_mode
                except OSError:
                    continue
                if not stat.S_ISREG(mode):
                    continue
                if _ignored_path(relative):
                    yield SourceFile(relative, "")
                    continue
                try:
                    if path.stat().st_size > MAX_SOURCE_FILE_BYTES:
                        yield SourceFile(relative, "x" * (MAX_SOURCE_FILE_BYTES + 1))
                        continue
                    raw = path.read_bytes()
                    yield SourceFile(relative, raw.decode("utf-8"))
                except (OSError, UnicodeDecodeError):
                    yield SourceFile(relative, "\x00")

    return _process_files(files(), known_file_hashes)


def ingest_zip(
    archive: bytes,
    known_file_hashes: Mapping[str, str] | None = None,
) -> IngestionResult:
    if len(archive) > MAX_ARCHIVE_BYTES:
        raise ValueError("ZIP archive exceeds the upload size limit")
    files: list[SourceFile] = []
    total_uncompressed = 0
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as source:
            infos = source.infolist()
            if len(infos) > MAX_ARCHIVE_FILES:
                raise ValueError("ZIP archive exceeds the file count limit")
            for info in infos:
                if info.is_dir():
                    continue
                path = _safe_relative_path(info.filename)
                if path is None:
                    raise ValueError("ZIP archive contains an unsafe path")
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise ValueError("ZIP archive must not contain symbolic links")
                if info.flag_bits & 0x1:
                    raise ValueError("Encrypted ZIP entries are not supported")
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_ARCHIVE_BYTES:
                    raise ValueError("ZIP archive expands beyond the size limit")
                if info.file_size > MAX_SOURCE_FILE_BYTES:
                    files.append(SourceFile(path, "x" * (MAX_SOURCE_FILE_BYTES + 1)))
                    continue
                try:
                    with source.open(info) as entry:
                        raw = entry.read(MAX_SOURCE_FILE_BYTES + 1)
                    if len(raw) > MAX_SOURCE_FILE_BYTES:
                        files.append(SourceFile(path, "x" * (MAX_SOURCE_FILE_BYTES + 1)))
                        continue
                    if len(raw) != info.file_size:
                        raise ValueError("ZIP entry size did not match its directory metadata")
                    files.append(SourceFile(path, raw.decode("utf-8")))
                except UnicodeDecodeError:
                    files.append(SourceFile(path, "\x00"))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, RuntimeError) as error:
        raise ValueError(
            "ZIP archive is invalid or uses an unsupported compression method"
        ) from error
    return _process_files(files, known_file_hashes)
