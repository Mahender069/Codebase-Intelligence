from __future__ import annotations

from dataclasses import dataclass

from tree_sitter import Node, Tree
from tree_sitter_language_pack import get_parser

MAX_GRAPH_AST_NODES = 100_000
MAX_GRAPH_TOP_LEVEL_NODES = 500
GRAPH_EXTRACTOR_VERSION = "graph-v1"
MODULE_SCOPE = "<module>"
_DEFINITION_KINDS = {
    "class_declaration": "class",
    "class_definition": "class",
    "enum_declaration": "enum",
    "function_declaration": "function",
    "function_definition": "function",
    "interface_declaration": "interface",
    "method_definition": "method",
    "type_alias_declaration": "type",
}
_CALL_TYPES = {"call", "call_expression", "new_expression"}
_FUNCTION_VALUES = {"arrow_function", "function_expression"}
_IMPORT_TYPES = {"import_from_statement", "import_statement"}


@dataclass(frozen=True)
class ExtractedSymbol:
    path: str
    name: str
    qualified_name: str
    kind: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class ExtractedEdge:
    path: str
    source_symbol: str
    target_symbol: str
    edge_type: str
    line_number: int


@dataclass(frozen=True)
class GraphExtraction:
    symbols: tuple[ExtractedSymbol, ...]
    edges: tuple[ExtractedEdge, ...]
    truncated: bool


def _text(source: bytes, node: Node | None) -> str | None:
    if node is None:
        return None
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace").strip()


def _symbol_name(node: Node, source: bytes) -> tuple[str, str] | None:
    if node.type in _DEFINITION_KINDS:
        name = _text(source, node.child_by_field_name("name"))
        kind = _DEFINITION_KINDS[node.type]
    elif node.type == "variable_declarator":
        value = node.child_by_field_name("value")
        if value is None or value.type not in _FUNCTION_VALUES:
            return None
        name = _text(source, node.child_by_field_name("name"))
        kind = "function"
    else:
        return None
    if not name or len(name) > 256:
        return None
    return name, kind


def _import_target(node: Node, source: bytes) -> str | None:
    if node.type == "import_from_statement":
        target = _text(source, node.child_by_field_name("module_name"))
        return target[:512] if target else None
    if node.type != "import_statement":
        return None
    target = _text(source, node.child_by_field_name("source"))
    if target:
        return target.strip("'\"")[:512]
    first_child = node.named_children[0] if node.named_children else None
    target = _text(source, first_child)
    return target[:512] if target else None


def extract_graph(
    path: str,
    source_text: str,
    language: str,
    *,
    tree: Tree | None = None,
) -> GraphExtraction:
    source = source_text.encode("utf-8")
    if tree is None:
        parser = get_parser(language)
        tree = parser.parse(source)
    root = tree.root_node
    if root.named_child_count > MAX_GRAPH_TOP_LEVEL_NODES:
        return GraphExtraction((), (), truncated=True)
    symbols: list[ExtractedSymbol] = []
    edges: list[ExtractedEdge] = []
    cursor = root.walk()
    scope: tuple[str, ...] = ()
    scope_kinds: tuple[str, ...] = ()
    parent_scopes: list[tuple[tuple[str, ...], tuple[str, ...]]] = []
    visited = 0

    while True:
        node = cursor.node
        if node is None:
            break
        visited += 1
        if visited > MAX_GRAPH_AST_NODES:
            return GraphExtraction(tuple(symbols), tuple(edges), truncated=True)

        child_scope = scope
        child_scope_kinds = scope_kinds
        definition = _symbol_name(node, source)
        if definition is not None:
            name, kind = definition
            if node.type == "function_definition" and scope_kinds and scope_kinds[-1] == "class":
                kind = "method"
            child_scope = (*scope, name)
            if len(".".join(child_scope)) > 512:
                child_scope = (name,)
                child_scope_kinds = (kind,)
            else:
                child_scope_kinds = (*scope_kinds, kind)
            symbols.append(
                ExtractedSymbol(
                    path=path,
                    name=name,
                    qualified_name=".".join(child_scope),
                    kind=kind,
                    start_line=node.start_point.row + 1,
                    end_line=node.end_point.row + 1,
                )
            )

        if node.type in _IMPORT_TYPES:
            target = _import_target(node, source)
            if target:
                edges.append(
                    ExtractedEdge(
                        path=path,
                        source_symbol=".".join(scope) or MODULE_SCOPE,
                        target_symbol=target,
                        edge_type="import",
                        line_number=node.start_point.row + 1,
                    )
                )
        elif node.type in _CALL_TYPES:
            target = _text(
                source,
                node.child_by_field_name("function") or node.child_by_field_name("constructor"),
            )
            if target and len(target) <= 512:
                edges.append(
                    ExtractedEdge(
                        path=path,
                        source_symbol=".".join(scope) or MODULE_SCOPE,
                        target_symbol=target,
                        edge_type="call",
                        line_number=node.start_point.row + 1,
                    )
                )

        if cursor.goto_first_child():
            parent_scopes.append((child_scope, child_scope_kinds))
            scope = child_scope
            scope_kinds = child_scope_kinds
            continue

        while parent_scopes:
            if cursor.goto_next_sibling():
                scope, scope_kinds = parent_scopes[-1]
                break
            cursor.goto_parent()
            scope, scope_kinds = parent_scopes.pop()
        else:
            break

    unique_edges = {
        (edge.path, edge.source_symbol, edge.target_symbol, edge.edge_type, edge.line_number): edge
        for edge in edges
    }
    return GraphExtraction(tuple(symbols), tuple(unique_edges.values()), truncated=False)
