from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .common import (
    json_text,
    line_count_text,
    load_json,
    write_json,
)


class DocsError(RuntimeError):
    pass


@dataclass(slots=True)
class Document:
    path: Path
    relative: str
    node_id: str
    title: str
    summary: str
    parent: str
    status: str
    lines: list[str]
    sections: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class BuildResult:
    warnings: list[str]
    files: list[Path]


HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def _slug(value: str) -> str:
    result: list[str] = []
    pending_dash = False
    for character in value.casefold().strip():
        if character.isalnum() or character in {"_", "-"}:
            if pending_dash and result and result[-1] != "-":
                result.append("-")
            result.append(character)
            pending_dash = False
        else:
            pending_dash = True
    return "".join(result).strip("-") or "section"


def _parse_frontmatter(path: Path, lines: list[str]) -> dict[str, Any]:
    if not lines or lines[0].strip() != "+++":
        raise DocsError(f"{path}: TOML frontmatter must start with +++")
    try:
        end = next(index for index, line in enumerate(lines[1:], 1) if line.strip() == "+++")
    except StopIteration as exc:
        raise DocsError(f"{path}: unterminated TOML frontmatter") from exc
    try:
        return tomllib.loads("\n".join(lines[1:end]))
    except tomllib.TOMLDecodeError as exc:
        raise DocsError(f"{path}: invalid TOML frontmatter: {exc}") from exc


def _summary(lines: list[str], start: int, end: int, fallback: str) -> str:
    for line in lines[start:end]:
        value = line.strip()
        if value and not value.startswith(("#", "<!--", "```")):
            return value[:160]
    return fallback


def _section_nodes(document: Document) -> list[dict[str, Any]]:
    headings: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for index, line in enumerate(document.lines, 1):
        match = HEADING.match(line)
        if not match:
            continue
        level = len(match.group(1))
        title = match.group(2).strip()
        if level == 1 and title == document.title and not headings:
            continue
        slug = _slug(title)
        seen[slug] = seen.get(slug, 0) + 1
        suffix = f"-{seen[slug]}" if seen[slug] > 1 else ""
        headings.append(
            {
                "level": level,
                "line": index,
                "node_id": f"{document.node_id}#{slug}{suffix}",
                "title": title,
            }
        )
    for position, heading in enumerate(headings):
        end = len(document.lines)
        for candidate in headings[position + 1 :]:
            if candidate["level"] <= heading["level"]:
                end = candidate["line"] - 1
                break
        heading["end"] = end
        heading["summary"] = _summary(
            document.lines, heading["line"], end, heading["title"]
        )

    roots: list[dict[str, Any]] = []
    stack: list[tuple[int, dict[str, Any]]] = []
    for heading in headings:
        node = _node(
            heading["node_id"], heading["title"], heading["summary"], "section",
            document.relative, heading["line"], heading["end"], [],
        )
        while stack and stack[-1][0] >= heading["level"]:
            stack.pop()
        if stack:
            stack[-1][1]["nodes"].append(node)
        else:
            roots.append(node)
        stack.append((heading["level"], node))
    return roots


def _node(
    node_id: str,
    title: str,
    summary: str,
    kind: str,
    ref: str,
    start: int,
    end: int,
    nodes: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "node_id": node_id,
        "title": title,
        "summary": summary,
        "kind": kind,
        "ref": ref,
        "start_index": start,
        "end_index": end,
        "nodes": nodes,
    }


def _load_documents(root: Path) -> tuple[list[Document], list[str]]:
    wiki = root / "docs" / "wiki"
    warnings: list[str] = []
    documents: list[Document] = []
    identifiers: set[str] = set()
    for path in sorted(wiki.rglob("*.md")) if wiki.exists() else []:
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        metadata = _parse_frontmatter(path, lines)
        missing = [key for key in ("id", "title", "summary") if not metadata.get(key)]
        if missing:
            raise DocsError(f"{path}: missing frontmatter field {missing[0]}")
        node_id = str(metadata["id"])
        if node_id in identifiers:
            raise DocsError(f"duplicate document id: {node_id}")
        identifiers.add(node_id)
        document = Document(
            path=path,
            relative=path.relative_to(root / "docs").as_posix(),
            node_id=node_id,
            title=str(metadata["title"]),
            summary=str(metadata["summary"]),
            parent=str(metadata.get("parent", "")),
            status=str(metadata.get("status", "current")),
            lines=lines,
        )
        document.sections = _section_nodes(document)
        documents.append(document)
    by_id = {document.node_id: document for document in documents}
    for document in documents:
        if document.parent and document.parent not in by_id:
            raise DocsError(f"{document.node_id}: unknown parent {document.parent}")
    _check_parent_cycles(by_id)
    return documents, warnings


def _check_parent_cycles(documents: dict[str, Document]) -> None:
    for node_id in documents:
        seen: set[str] = set()
        current = node_id
        while current:
            if current in seen:
                raise DocsError(f"document parent cycle contains {current}")
            seen.add(current)
            current = documents[current].parent if current in documents else ""


def _safe_name(node_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", node_id).strip("-")


def _walk_nodes(nodes: Iterable[dict[str, Any]]) -> Iterable[dict[str, Any]]:
    for node in nodes:
        yield node
        yield from _walk_nodes(node["nodes"])


def _split_children(
    parent_id: str,
    nodes: list[dict[str, Any]],
    generated: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    for node in nodes:
        node["nodes"] = _split_children(node["node_id"], node["nodes"], generated)
    if line_count_text(json_text({"nodes": nodes})) <= 300:
        return nodes
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for node in nodes:
        candidate = [*current, node]
        if current and line_count_text(json_text({"nodes": candidate})) > 300:
            chunks.append(current)
            current = [node]
        else:
            current = candidate
    if current:
        chunks.append(current)
    stubs: list[dict[str, Any]] = []
    for index, chunk in enumerate(chunks, 1):
        shard_id = f"{parent_id}@{index}"
        ref = f"indexes/{_safe_name(shard_id)}.json"
        generated[ref] = _node(
            shard_id, f"{parent_id} 分片 {index}", f"{len(chunk)} 个索引节点。",
            "index", "", min(node["start_index"] for node in chunk),
            max(node["end_index"] for node in chunk), chunk,
        )
        stubs.append(
            _node(
                shard_id, f"索引分片 {index}", f"{len(chunk)} 个节点。", "index",
                ref, generated[ref]["start_index"], generated[ref]["end_index"], [],
            )
        )
    return stubs


def _validate_relations(manifest: dict[str, Any], known: set[str]) -> None:
    typed_edges: dict[str, dict[str, list[str]]] = {}
    for relation in manifest.get("relations", []):
        source = str(relation.get("from", ""))
        target = str(relation.get("to", ""))
        relation_type = str(relation.get("type", ""))
        if source not in known or target not in known:
            raise DocsError(f"relation references unknown node: {source} -> {target}")
        if not relation_type:
            raise DocsError("relation type is required")
        typed_edges.setdefault(relation_type, {}).setdefault(source, []).append(target)
    for relation_type, graph in typed_edges.items():
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(node_id: str) -> None:
            if node_id in visiting:
                raise DocsError(f"{relation_type} relation cycle contains {node_id}")
            if node_id in visited:
                return
            visiting.add(node_id)
            for target in graph.get(node_id, []):
                visit(target)
            visiting.remove(node_id)
            visited.add(node_id)

        for node_id in graph:
            visit(node_id)


def _render(root: Path, documents: list[Document]) -> dict[Path, str]:
    by_parent: dict[str, list[Document]] = {}
    for document in documents:
        by_parent.setdefault(document.parent, []).append(document)
    for children in by_parent.values():
        children.sort(key=lambda item: item.node_id)
    generated_shards: dict[str, dict[str, Any]] = {}

    def doc_stub(document: Document, *, index_ref: bool) -> dict[str, Any]:
        ref = f"indexes/{_safe_name(document.node_id)}.json" if index_ref else document.relative
        return _node(
            document.node_id, document.title, document.summary, "document", ref,
            1, len(document.lines), [],
        )

    for document in documents:
        child_nodes = [doc_stub(child, index_ref=True) for child in by_parent.get(document.node_id, [])]
        content_nodes = [*document.sections, *child_nodes]
        content_nodes = _split_children(document.node_id, content_nodes, generated_shards)
        ref = f"indexes/{_safe_name(document.node_id)}.json"
        generated_shards[ref] = _node(
            document.node_id, document.title, document.summary, "document", document.relative,
            1, len(document.lines), content_nodes,
        )
    root_nodes = [doc_stub(document, index_ref=True) for document in by_parent.get("", [])]
    root_nodes = _split_children("wiki.root", root_nodes, generated_shards)
    root_index = _node(
        "wiki.root", "CompetitorLens Wiki", "项目知识索引。", "project", "", 0, 0, root_nodes
    )
    lines = ["# CompetitorLens Wiki Index", "", "由 `specctl docs build` 确定性生成。", ""]

    def markdown_tree(document: Document, depth: int) -> None:
        lines.append(
            f"{'  ' * depth}- `{document.node_id}` [{document.title}]({document.relative}) - {document.summary}"
        )
        for child in by_parent.get(document.node_id, []):
            markdown_tree(child, depth + 1)

    for document in by_parent.get("", []):
        markdown_tree(document, 0)
    rendered = {
        root / "docs" / "index.json": json_text(root_index),
        root / "docs" / "index.md": "\n".join(lines).rstrip() + "\n",
    }
    for ref, shard in generated_shards.items():
        value = json_text(shard)
        rendered[root / "docs" / ref] = value
    return rendered


def build_docs(root: Path, *, write: bool = True) -> BuildResult:
    root = root.resolve()
    documents, warnings = _load_documents(root)
    manifest_path = root / "docs" / "manifest.json"
    manifest = load_json(manifest_path, default={"version": 1, "documents": {}, "relations": []})
    known = {document.node_id for document in documents}
    for document in documents:
        known.update(node["node_id"] for node in _walk_nodes(document.sections))
    _validate_relations(manifest, known)
    rendered = _render(root, documents)
    if write:
        write_json(manifest_path, manifest)
        index_dir = root / "docs" / "indexes"
        if index_dir.exists():
            for path in index_dir.glob("*.json"):
                path.unlink()
        for path, content in rendered.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    return BuildResult(warnings, sorted(rendered))


def check_docs(root: Path) -> BuildResult:
    root = root.resolve()
    documents, warnings = _load_documents(root)
    manifest = load_json(root / "docs" / "manifest.json")
    known = {document.node_id for document in documents}
    for document in documents:
        known.update(node["node_id"] for node in _walk_nodes(document.sections))
    _validate_relations(manifest, known)
    expected = _render(root, documents)
    for path, content in expected.items():
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            raise DocsError(f"generated documentation index is stale: {path.relative_to(root)}")
    expected_paths = set(expected)
    for path in (root / "docs" / "indexes").glob("*.json"):
        if path not in expected_paths:
            raise DocsError(f"orphan generated index: {path.relative_to(root)}")
    return BuildResult(warnings, sorted(expected))


def _all_index_nodes(root: Path) -> Iterable[dict[str, Any]]:
    paths = [root / "docs" / "index.json", *sorted((root / "docs" / "indexes").glob("*.json"))]
    for path in paths:
        if path.exists():
            payload = load_json(path)
            yield payload
            yield from _walk_nodes(payload.get("nodes", []))


def find_node(root: Path, node_id: str) -> dict[str, Any]:
    matches = [node for node in _all_index_nodes(root.resolve()) if node.get("node_id") == node_id]
    if not matches:
        raise DocsError(f"unknown documentation node: {node_id}")
    preferred = next((node for node in matches if node.get("kind") != "index" and node.get("nodes")), None)
    return preferred or matches[-1]


def read_node(root: Path, node_id: str) -> str:
    root = root.resolve()
    node = find_node(root, node_id)
    ref = str(node.get("ref", ""))
    if not ref or ref.startswith("indexes/"):
        if node_id.startswith("wiki.") and "#" not in node_id:
            shard = load_json(root / "docs" / f"indexes/{_safe_name(node_id)}.json")
            ref = shard["ref"]
            node = shard
        else:
            raise DocsError(f"node {node_id} does not reference readable Markdown")
    path = root / "docs" / ref
    lines = path.read_text(encoding="utf-8").splitlines()
    start = max(1, int(node["start_index"]))
    end = min(len(lines), int(node["end_index"]))
    return "\n".join(lines[start - 1 : end]).rstrip()


def describe_docs(root: Path) -> str:
    index = load_json(root.resolve() / "docs" / "index.json")
    children = ", ".join(f"{node['node_id']} ({node['title']})" for node in index["nodes"])
    return f"{index['title']}: {index['summary']}\n{children}"


def tree_docs(root: Path, node_id: str = "wiki.root") -> str:
    root = root.resolve()
    start = find_node(root, node_id)
    lines: list[str] = []
    visited_refs: set[str] = set()

    def render(node: dict[str, Any], depth: int) -> None:
        lines.append(f"{'  ' * depth}- {node['node_id']}: {node['title']}")
        children = node.get("nodes", [])
        ref = str(node.get("ref", ""))
        if not children and ref.startswith("indexes/") and ref not in visited_refs:
            visited_refs.add(ref)
            children = load_json(root / "docs" / ref).get("nodes", [])
        for child in children:
            render(child, depth + 1)

    render(start, 0)
    return "\n".join(lines)
