from __future__ import annotations

from app.ingestion.graph import extract_graph


def test_python_graph_extracts_definitions_imports_and_calls() -> None:
    source = (
        "from pkg.helpers import load_data\n\n"
        "class Store:\n"
        "    def get(self):\n"
        "        return load_data()\n\n"
        "def build_store():\n"
        "    return Store()\n"
    )

    graph = extract_graph("src/store.py", source, "python")

    assert {(symbol.qualified_name, symbol.kind) for symbol in graph.symbols} == {
        ("Store", "class"),
        ("Store.get", "method"),
        ("build_store", "function"),
    }
    assert {(edge.source_symbol, edge.target_symbol, edge.edge_type) for edge in graph.edges} == {
        ("<module>", "pkg.helpers", "import"),
        ("Store.get", "load_data", "call"),
        ("build_store", "Store", "call"),
    }
    assert not graph.truncated


def test_typescript_graph_extracts_imports_interfaces_and_method_calls() -> None:
    source = (
        'import { readRecord } from "./records";\n'
        "export interface RecordItem { id: string }\n"
        "export class Store {\n"
        "  get(id: string) { return readRecord(id); }\n"
        "}\n"
    )

    graph = extract_graph("src/store.ts", source, "typescript")

    assert {(symbol.name, symbol.kind) for symbol in graph.symbols} == {
        ("RecordItem", "interface"),
        ("Store", "class"),
        ("get", "method"),
    }
    assert {(edge.source_symbol, edge.target_symbol, edge.edge_type) for edge in graph.edges} == {
        ("<module>", "./records", "import"),
        ("Store.get", "readRecord", "call"),
    }
