from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from app.ingestion.pipeline import (
    MAX_CHUNK_LINES,
    ingest_directory,
    ingest_zip,
)


def _archive(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, content in entries.items():
            archive.writestr(path, content)
    return buffer.getvalue()


def test_python_ast_chunks_keep_symbol_and_exact_source_lines() -> None:
    source = (
        "import os\n\n"
        "# Explain the helper.\n"
        "def first():\n"
        "    return os.getcwd()\n\n"
        "class Second:\n"
        "    pass\n"
    )
    result = ingest_zip(_archive({"pkg/module.py": source.encode()}))

    assert result.files_indexed == 1
    assert len(result.chunks) == 1
    chunk = result.chunks[0]
    assert chunk.path == "pkg/module.py"
    assert chunk.language == "python"
    assert chunk.start_line == 1
    assert chunk.end_line == 8
    assert chunk.chunker == "ast-v1"
    assert "def first" in chunk.content
    assert "# Explain the helper." in chunk.content
    assert "class Second" in chunk.content
    assert chunk.symbol is None


@pytest.mark.parametrize(
    ("path", "source", "language", "symbol"),
    [
        ("src/file.ts", "export function loadData() { return 1; }\n", "typescript", "loadData"),
        ("src/file.tsx", "export function View() { return <div />; }\n", "tsx", "View"),
        ("src/file.js", "function start() { return true; }\n", "javascript", "start"),
    ],
)
def test_tree_sitter_supports_typescript_and_javascript(
    path: str,
    source: str,
    language: str,
    symbol: str,
) -> None:
    result = ingest_zip(_archive({path: source.encode()}))

    assert len(result.chunks) == 1
    assert result.chunks[0].language == language
    assert result.chunks[0].symbol == symbol
    assert result.chunks[0].chunker == "ast-v1"


def test_ast_chunking_handles_many_declarations_without_losing_source_lines() -> None:
    source = "".join(
        f"export function item_{index}() {{ return {index}; }}\n" for index in range(1_000)
    )
    result = ingest_zip(_archive({"src/large.ts": source.encode()}))

    assert result.files_indexed == 1
    assert result.chunks
    assert result.graph_truncated_files == 1
    assert result.chunks[0].start_line == 1
    assert result.chunks[-1].end_line == 1_000
    assert all(chunk.end_line - chunk.start_line + 1 <= MAX_CHUNK_LINES for chunk in result.chunks)
    assert all(chunk.chunker == "ast-v1" for chunk in result.chunks)


def test_invalid_syntax_and_oversized_ast_nodes_use_bounded_fallback() -> None:
    invalid = "def broken(:\n    pass\n"
    large_function = "def huge():\n" + "".join(
        f"    value_{index} = {index}\n" for index in range(MAX_CHUNK_LINES + 20)
    )
    result = ingest_zip(
        _archive(
            {
                "broken.py": invalid.encode(),
                "huge.py": large_function.encode(),
            }
        )
    )

    fallbacks = [chunk for chunk in result.chunks if chunk.chunker.startswith("sliding-window-v1")]
    assert len(fallbacks) >= 3
    assert all(chunk.end_line - chunk.start_line + 1 <= MAX_CHUNK_LINES for chunk in fallbacks)
    assert all(
        "syntax_error_fallback" in chunk.chunker or "oversized_ast_node_fallback" in chunk.chunker
        for chunk in fallbacks
    )


def test_filters_unsupported_generated_binary_and_secret_files() -> None:
    archive = _archive(
        {
            "src/app.py": b"def safe():\n    return True\n",
            "package-lock.json": b'{"name":"generated"}',
            "dist/bundle.js": b"function generated() {}",
            "src/data.py": b"\x00binary",
            "src/credentials.py": b'api_key = "0123456789abcdef0123456789"',
            "README.md": b"not indexed",
        }
    )
    result = ingest_zip(archive)

    assert [chunk.path for chunk in result.chunks] == ["src/app.py"]
    reasons = dict(result.skip_reasons)
    assert reasons["ignored_path_or_language"] == 3
    assert reasons["binary_file"] == 1
    assert reasons["secret_detected"] == 1


def test_zip_rejects_traversal_and_symlinks() -> None:
    with pytest.raises(ValueError, match="unsafe path"):
        ingest_zip(_archive({"../outside.py": b"pass\n"}))

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        info = zipfile.ZipInfo("src/link.py")
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        archive.writestr(info, "target.py")
    with pytest.raises(ValueError, match="symbolic links"):
        ingest_zip(buffer.getvalue())


def test_local_directory_prunes_ignored_directories_and_symlinks(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "src" / "app.py").write_text("def app():\n    return 1\n", encoding="utf-8")
    (tmp_path / "node_modules" / "bad.py").write_text("secret = 1\n", encoding="utf-8")
    result = ingest_directory(tmp_path)

    assert {chunk.path for chunk in result.chunks} == {"src/app.py"}
    assert result.files_seen == 1


def test_unchanged_files_skip_chunk_generation() -> None:
    archive = _archive({"src/app.py": b"def app():\n    return 1\n"})
    first = ingest_zip(archive)
    hashes = {file.path: file.content_hash for file in first.files}

    second = ingest_zip(archive, known_file_hashes=hashes)

    assert second.chunks == ()
    assert second.files_indexed == 0
    assert second.files_unchanged == 1
    assert second.files[0].status == "unchanged"
