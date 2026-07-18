from __future__ import annotations

import difflib
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .common import load_json, write_json
from .docs import DocsError, build_docs, check_docs


class ChangeError(RuntimeError):
    pass


STAGES = ["discover", "scope", "plan", "execute", "verify", "document", "close"]
EVIDENCE_PHASES = ["red", "green-unit", "green-flow", "regression", "verified"]
BOUNDARY_CATEGORIES = {
    "invalid_input",
    "idempotency",
    "ordering",
    "concurrency",
    "retry",
    "partial_failure",
    "cancellation_recovery",
    "security",
    "compatibility",
    "observability",
}
TASK_FIELDS = {
    "id",
    "context",
    "goal",
    "depends_on",
    "boundary_refs",
    "files",
    "tests",
    "evidence",
    "acceptance",
    "status",
}
LEGACY_TASK_FIELDS = {
    "id",
    "goal",
    "depends_on",
    "requirement_refs",
    "flow_refs",
    "node_refs",
    "boundary_refs",
    "assets",
    "gaps",
    "changes",
    "tests",
    "acceptance",
    "evidence",
    "conflicts",
    "wiki_impact",
    "status",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def active_change(root: Path, change_id: str) -> Path:
    path = root.resolve() / "docs" / "changes" / "active" / change_id
    if not path.is_dir():
        raise ChangeError(f"active change not found: {change_id}")
    return path


def workspace(root: Path, developer: str, change_id: str) -> Path:
    return root.resolve() / ".project" / "workspaces" / developer / change_id


def _write_resume(path: Path, status: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# Change Resume\n\n"
        f"- Change: `{status['change_id']}`\n"
        f"- Stage: `{status['stage']}`\n"
        f"- Updated: `{status['updated_at']}`\n"
        f"- Next: {status.get('next_action') or '按阶段门禁继续。'}\n",
        encoding="utf-8",
    )


def new_change(
    root: Path,
    change_id: str,
    developer: str,
    title: str,
    *,
    compact: bool = False,
    agent: str | None = None,
    model: str | None = None,
    cr_agent: str | None = None,
) -> Path:
    root = root.resolve()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", change_id):
        raise ChangeError("change id must use lowercase letters, digits, and hyphens")
    change = root / "docs" / "changes" / "active" / change_id
    if change.exists():
        raise ChangeError(f"change already exists: {change_id}")
    change.mkdir(parents=True)
    (change / "requirements.md").write_text(
        f"# {title}\n\n## REQ-001 核心目标\n\n{title}。\n",
        encoding="utf-8",
    )
    write_json(
        change / "scope.json",
        {
            "flows": [],
            "nodes": [],
            "boundaries": [],
            "boundary_coverage": [],
            "open_questions": [],
            "confirmations": {"chain": False, "boundaries": False},
        },
    )
    write_json(change / "plan.json", {"version": 2, "tasks": []})
    write_json(change / "traceability.json", {"chains": []})
    write_json(change / "evidence.json", {"version": 1, "entries": []})
    metadata = {
        "id": change_id,
        "title": title,
        "developer": developer,
        "created_at": _now(),
        "compact": compact,
    }
    if agent is not None:
        if not agent.strip():
            raise ChangeError("agent must be a non-empty name")
        metadata["agent"] = agent.strip()
    if cr_agent is not None:
        if not cr_agent.strip():
            raise ChangeError("cr_agent must be a non-empty name")
        metadata["cr_agent"] = cr_agent.strip()
    if model is not None:
        if not model.strip():
            raise ChangeError("model must be a non-empty model spec")
        metadata["model"] = model.strip()
    write_json(change / "change.json", metadata)

    work = workspace(root, developer, change_id)
    status = {
        "change_id": change_id,
        "developer": developer,
        "stage": "discover",
        "updated_at": _now(),
        "next_action": "同步 CodeGraph 并通过 Wiki 索引完成资产盘点。",
    }
    write_json(work / "status.json", status)
    _write_resume(work / "resume.md", status)
    base = work / "wiki-base"
    for path in sorted((root / "docs" / "wiki").rglob("*.md")) if (root / "docs" / "wiki").exists() else []:
        target = base / path.relative_to(root / "docs" / "wiki")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    return change


def _identified(
    items: list[dict[str, Any]], *, label: str, prefix: str
) -> dict[str, dict[str, Any]]:
    identified: dict[str, dict[str, Any]] = {}
    for item in items:
        item_id = str(item.get("id", ""))
        if not item_id.startswith(prefix):
            raise ChangeError(f"invalid {label} id: {item_id or 'missing'}")
        if item_id in identified:
            raise ChangeError(f"duplicate {label} id: {item_id}")
        identified[item_id] = item
    return identified


def _check_open_questions(scope: dict[str, Any]) -> None:
    open_questions = [
        item for item in scope.get("open_questions", []) if item.get("status") != "resolved"
    ]
    if open_questions:
        raise ChangeError(f"open question blocks plan: {open_questions[0].get('id', 'unknown')}")


def check_scope_chain(change: Path) -> dict[str, Any]:
    scope = load_json(change / "scope.json")
    _check_open_questions(scope)
    flows = _identified(scope.get("flows", []), label="flow", prefix="FLOW-")
    nodes = _identified(scope.get("nodes", []), label="node", prefix="NODE-")
    if not flows or not nodes:
        raise ChangeError("scope must define at least one flow and node")
    referenced_nodes: set[str] = set()
    for flow_id, flow in flows.items():
        node_refs = list(flow.get("nodes", []))
        if not node_refs:
            raise ChangeError(f"{flow_id} has no nodes")
        if len(node_refs) != len(set(node_refs)):
            raise ChangeError(f"{flow_id} contains duplicate node references")
        for node_id in node_refs:
            if node_id not in nodes:
                raise ChangeError(f"{flow_id} references unknown node {node_id}")
            referenced_nodes.add(node_id)
    orphan_nodes = sorted(set(nodes) - referenced_nodes)
    if orphan_nodes:
        raise ChangeError(f"scope contains orphan node {orphan_nodes[0]}")
    return scope


def confirm_scope_chain(change: Path) -> dict[str, Any]:
    scope = check_scope_chain(change)
    confirmations = scope.setdefault(
        "confirmations", {"chain": False, "boundaries": False}
    )
    confirmations.setdefault("boundaries", False)
    confirmations["chain"] = True
    write_json(change / "scope.json", scope)
    return scope


def check_scope_boundaries(change: Path) -> dict[str, Any]:
    scope = check_scope_chain(change)
    confirmations = scope.get("confirmations", {})
    if confirmations.get("chain") is not True:
        raise ChangeError("chain confirmation is required before boundary analysis")
    nodes = _identified(scope.get("nodes", []), label="node", prefix="NODE-")
    boundaries = _identified(
        scope.get("boundaries", []), label="boundary", prefix="BOUND-"
    )
    for boundary_id, boundary in boundaries.items():
        category = str(boundary.get("category", ""))
        if category not in BOUNDARY_CATEGORIES:
            raise ChangeError(f"{boundary_id} has invalid category {category or 'missing'}")
        if not boundary.get("decision"):
            raise ChangeError(f"{boundary_id} has no decision")
        node_refs = list(boundary.get("node_refs", []))
        if not node_refs:
            raise ChangeError(f"{boundary_id} has no node references")
        for node_id in node_refs:
            if node_id not in nodes:
                raise ChangeError(f"{boundary_id} references unknown node {node_id}")

    for item in scope.get("boundary_coverage", []):
        if item.get("node_id") not in nodes:
            raise ChangeError("boundary coverage references unknown node")
        for boundary_id in list(item.get("boundary_refs", [])):
            if boundary_id not in boundaries:
                raise ChangeError(
                    f"boundary coverage references unknown boundary {boundary_id}"
                )
    return scope


def confirm_scope_boundaries(change: Path) -> dict[str, Any]:
    scope = check_scope_boundaries(change)
    scope["confirmations"]["boundaries"] = True
    write_json(change / "scope.json", scope)
    return scope


def check_scope(change: Path) -> dict[str, Any]:
    scope = check_scope_boundaries(change)
    if scope.get("confirmations", {}).get("boundaries") is not True:
        raise ChangeError("boundary confirmation is required before plan")
    return scope


def _markdown_cell(value: Any) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ").strip()


def render_scope(change: Path) -> str:
    """Render the in-progress scope as a chat-friendly Mermaid/table review."""
    scope = load_json(change / "scope.json")
    flows = list(scope.get("flows", []))
    nodes = {
        str(node.get("id")): node
        for node in scope.get("nodes", [])
        if node.get("id")
    }
    boundaries = list(scope.get("boundaries", []))
    questions = list(scope.get("open_questions", []))
    confirmations = scope.get("confirmations", {})

    lines = [
        "# Scope Review",
        "",
        f"- Chain confirmation: {'confirmed' if confirmations.get('chain') is True else 'pending'}",
        f"- Boundary confirmation: {'confirmed' if confirmations.get('boundaries') is True else 'pending'}",
        "",
        "## Complete flow",
        "",
    ]
    if flows:
        lines.extend(["```mermaid", "flowchart LR"])
        rendered_nodes: set[str] = set()
        rendered_edges: set[tuple[str, str]] = set()
        for flow in flows:
            flow_id = str(flow.get("id", "FLOW-UNKNOWN"))
            title = _markdown_cell(flow.get("title", flow_id)).replace('"', "'")
            lines.append(f"    %% {flow_id}: {title}")
            refs = [str(ref) for ref in flow.get("nodes", [])]
            for ref in refs:
                if ref not in rendered_nodes:
                    node = nodes.get(ref, {})
                    label = node.get("description") or node.get("label") or node.get("kind") or ref
                    label = _markdown_cell(label).replace('"', "'")
                    diagram_label = label if len(label) <= 96 else f"{label[:93]}..."
                    mermaid_id = re.sub(r"[^A-Za-z0-9_]", "_", ref)
                    lines.append(f'    {mermaid_id}["{ref}: {diagram_label}"]')
                    rendered_nodes.add(ref)
            for left, right in zip(refs, refs[1:]):
                edge = (left, right)
                if edge in rendered_edges:
                    continue
                left_id = re.sub(r"[^A-Za-z0-9_]", "_", left)
                right_id = re.sub(r"[^A-Za-z0-9_]", "_", right)
                lines.append(f"    {left_id} --> {right_id}")
                rendered_edges.add(edge)
        lines.extend(["```", "", "| Flow | Ordered nodes |", "| --- | --- |"])
        for flow in flows:
            refs = [str(ref) for ref in flow.get("nodes", [])]
            lines.append(
                f"| {_markdown_cell(flow.get('id'))} | {_markdown_cell(' → '.join(refs))} |"
            )
        lines.extend(["", "### Nodes", "", "| Node | Description |", "| --- | --- |"])
        for node_id, node in nodes.items():
            label = node.get("description") or node.get("label") or node.get("kind") or ""
            lines.append(f"| {_markdown_cell(node_id)} | {_markdown_cell(label)} |")
    else:
        lines.append("No flow has been recorded yet.")

    lines.extend(["", "## Material boundaries", ""])
    if boundaries:
        lines.extend([
            "| Boundary | Affected nodes or edges | Decision |",
            "| --- | --- | --- |",
        ])
        for boundary in boundaries:
            refs = list(boundary.get("node_refs", [])) + list(boundary.get("edge_refs", []))
            lines.append(
                f"| {_markdown_cell(boundary.get('id'))} ({_markdown_cell(boundary.get('category'))}) | "
                f"{_markdown_cell(', '.join(map(str, refs)))} | {_markdown_cell(boundary.get('decision'))} |"
            )
    else:
        lines.append("No material boundary decisions have been recorded.")

    lines.extend(["", "## Scope questions", ""])
    unresolved = [question for question in questions if question.get("status") != "resolved"]
    if questions:
        lines.extend(["| Question | Status | Decision |", "| --- | --- | --- |"])
        for question in questions:
            lines.append(
                f"| {_markdown_cell(question.get('id'))}: {_markdown_cell(question.get('question'))} | "
                f"{_markdown_cell(question.get('status', 'open'))} | {_markdown_cell(question.get('decision'))} |"
            )
    else:
        lines.append("No scope questions are recorded.")
    if unresolved:
        lines.extend(["", f"{len(unresolved)} unresolved scope question(s) remain."])
    return "\n".join(lines) + "\n"


def _requirements(change: Path) -> set[str]:
    value = (change / "requirements.md").read_text(encoding="utf-8")
    return set(re.findall(r"^##\s+(REQ-[A-Z0-9-]+)\b", value, re.MULTILINE))


def _load_tasks(change: Path) -> dict[str, dict[str, Any]]:
    compact_plan = change / "plan.json"
    compact_payload = load_json(compact_plan) if compact_plan.is_file() else None
    if compact_payload and compact_payload.get("tasks"):
        indexed_tasks = [
            (str(task.get("id", "")), task, compact_plan)
            for task in compact_payload.get("tasks", [])
        ]
    elif (change / "plan" / "index.json").is_file():
        index = load_json(change / "plan" / "index.json")
        indexed_tasks = []
        for item in index.get("tasks", []):
            task_id = str(item.get("id", ""))
            ref = str(item.get("ref", ""))
            path = change / "plan" / ref
            if not task_id or not ref or not path.is_file():
                raise ChangeError(f"broken plan task reference: {task_id or ref}")
            indexed_tasks.append((task_id, load_json(path), path))
    else:
        indexed_tasks = []
    tasks: dict[str, dict[str, Any]] = {}
    for task_id, task, path in indexed_tasks:
        if not task_id:
            raise ChangeError("plan task is missing id")
        if task.get("id") != task_id:
            raise ChangeError(f"plan task id mismatch: {task_id}")
        if task_id in tasks:
            raise ChangeError(f"duplicate task id: {task_id}")
        if not TASK_FIELDS.issubset(task):
            if not LEGACY_TASK_FIELDS.issubset(task):
                missing = sorted(TASK_FIELDS - set(task))
                raise ChangeError(f"{task_id} is missing field {missing[0]}")
            task = {
                **task,
                "context": {
                    "requirements": task.get("requirement_refs", []),
                    "flows": task.get("flow_refs", []),
                    "nodes": task.get("node_refs", []),
                    "wiki": task.get("wiki_impact", []),
                    "code": task.get("assets", []),
                },
                "files": {"modify": task.get("changes", []), "add": []},
            }
        tasks[task_id] = task
    if not tasks:
        raise ChangeError("plan has no tasks")
    return tasks


def _check_dag(tasks: dict[str, dict[str, Any]]) -> None:
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(task_id: str) -> None:
        if task_id in visiting:
            raise ChangeError(f"task DAG cycle contains {task_id}")
        if task_id in visited:
            return
        visiting.add(task_id)
        for dependency in tasks[task_id].get("depends_on", []):
            if dependency not in tasks:
                raise ChangeError(f"{task_id} depends on unknown task {dependency}")
            visit(dependency)
        visiting.remove(task_id)
        visited.add(task_id)

    for task_id in tasks:
        visit(task_id)


def _task_test_ids(task: dict[str, Any]) -> list[str]:
    tests = task.get("tests", [])
    if isinstance(tests, list):
        ids = [item.get("id") if isinstance(item, dict) else item for item in tests]
    else:
        ids = []
    return [str(test_id) for test_id in ids if test_id]


def check_plan(change: Path) -> dict[str, dict[str, Any]]:
    scope = check_scope(change)
    tasks = _load_tasks(change)
    _check_dag(tasks)
    requirements = _requirements(change)
    flow_ids = {item["id"] for item in scope["flows"]}
    node_ids = {item["id"] for item in scope["nodes"]}
    boundary_ids = {item["id"] for item in scope["boundaries"]}
    for task_id, task in tasks.items():
        context = task.get("context", {})
        checks = (
            ("requirement", context.get("requirements", []), requirements),
            ("flow", context.get("flows", []), flow_ids),
            ("node", context.get("nodes", []), node_ids),
            ("boundary", task["boundary_refs"], boundary_ids),
        )
        for label, values, known in checks:
            if label != "boundary" and not values:
                raise ChangeError(f"{task_id} has no {label} references")
            unknown = [value for value in values if value not in known]
            if unknown:
                raise ChangeError(f"{task_id} references unknown {label} {unknown[0]}")
        if (
            not task["files"]
            or not _task_test_ids(task)
            or not task["evidence"]
            or not task["acceptance"]
        ):
            raise ChangeError(
                f"{task_id} must define files, tests, evidence, and acceptance"
            )

    chains = load_json(change / "traceability.json").get("chains", [])
    required_chain_fields = [
        "requirement", "flow", "nodes", "tasks", "tests", "code", "wiki"
    ]
    for chain in chains:
        missing = [field for field in required_chain_fields if not chain.get(field)]
        if missing:
            raise ChangeError(f"trace chain is missing {missing[0]}")
    for requirement in requirements:
        if not any(chain.get("requirement") == requirement for chain in chains):
            raise ChangeError(f"missing trace chain for {requirement}")
    for task_id, task in tasks.items():
        linked = [chain for chain in chains if task_id in chain.get("tasks", [])]
        if not linked:
            raise ChangeError(f"missing trace chain for {task_id}")
        tests = {test for chain in linked for test in chain.get("tests", [])}
        if not set(_task_test_ids(task)).issubset(tests):
            raise ChangeError(f"trace chain does not cover tests for {task_id}")
    return tasks


def split_plan(change: Path, source: Path) -> list[Path]:
    payload = load_json(source)
    tasks = payload.get("tasks", [])
    if not isinstance(tasks, list) or not tasks:
        raise ChangeError("plan source must contain a non-empty tasks list")
    written: list[Path] = []
    index: list[dict[str, str]] = []
    for task in tasks:
        task_id = str(task.get("id", ""))
        if not task_id:
            raise ChangeError("every split task requires an id")
        path = change / "plan" / "tasks" / f"{task_id}.json"
        write_json(path, task)
        written.append(path)
        index.append({"id": task_id, "ref": f"tasks/{task_id}.json"})
    write_json(change / "plan" / "index.json", {"version": 1, "tasks": index})
    compact_plan = change / "plan.json"
    if compact_plan.exists():
        compact_plan.unlink()
    return written


def build_context(change: Path, task_id: str) -> dict[str, Any]:
    tasks = check_plan(change)
    if task_id not in tasks:
        raise ChangeError(f"unknown task: {task_id}")
    task = tasks[task_id]
    scope = load_json(change / "scope.json")
    context_scope = {
        "flows": [
            item
            for item in scope["flows"]
            if item["id"] in task["context"].get("flows", [])
        ],
        "nodes": [
            item
            for item in scope["nodes"]
            if item["id"] in task["context"].get("nodes", [])
        ],
        "boundaries": [
            item for item in scope["boundaries"] if item["id"] in task["boundary_refs"]
        ],
        "boundary_coverage": [
            item
            for item in scope.get("boundary_coverage", [])
            if item.get("node_id") in task["context"].get("nodes", [])
            and any(
                ref in task["boundary_refs"]
                for ref in item.get("boundary_refs", [])
            )
        ],
        "confirmations": dict(scope.get("confirmations", {})),
    }
    chains = [
        chain
        for chain in load_json(change / "traceability.json").get("chains", [])
        if task_id in chain.get("tasks", [])
    ]
    requirement_text = (change / "requirements.md").read_text(encoding="utf-8")
    selected_requirements = {
        requirement: _requirement_section(requirement_text, requirement)
        for requirement in task["context"].get("requirements", [])
    }
    return {
        "task": task,
        "requirements": selected_requirements,
        "scope": context_scope,
        "traceability": chains,
    }


def _requirement_section(value: str, requirement: str) -> str:
    match = re.search(
        rf"^##\s+{re.escape(requirement)}\b.*?(?=^##\s+REQ-|\Z)",
        value,
        re.MULTILINE | re.DOTALL,
    )
    return match.group(0).strip() if match else ""


def _status(root: Path, change_id: str, developer: str) -> tuple[Path, dict[str, Any]]:
    path = workspace(root, developer, change_id) / "status.json"
    if not path.is_file():
        raise ChangeError(f"workspace status not found for {developer}/{change_id}")
    return path, load_json(path)


def transition_change(root: Path, change_id: str, developer: str, target: str) -> dict[str, Any]:
    change = active_change(root, change_id)
    path, status = _status(root, change_id, developer)
    current = str(status.get("stage"))
    if target not in STAGES:
        raise ChangeError(f"unknown stage: {target}")
    if target == current:
        return status
    expected = STAGES[STAGES.index(current) + 1] if current != STAGES[-1] else current
    if target != expected:
        raise ChangeError(f"invalid transition from {current}; next stage is {expected}")
    if target == "plan":
        check_scope(change)
    elif target == "execute":
        check_plan(change)
    elif target in {"verify", "document"}:
        check_plan(change)
        check_evidence(change)
    elif target == "close":
        verify_wiki(root, change)
        check_evidence(change)
    status["stage"] = target
    status["updated_at"] = _now()
    status["next_action"] = {
        "scope": "建立主数据链路并完成边界分析。",
        "plan": "生成并校验任务 DAG 与完整追踪链。",
        "execute": "按 red 到 verified 顺序执行任务。",
        "verify": "汇总回归结果与验收证据。",
        "document": "更新 Wiki 并生成语义 Diff。",
        "close": "压缩过程噪音并归档 Change。",
    }.get(target, "")
    write_json(path, status)
    _write_resume(path.with_name("resume.md"), status)
    return status


def record_evidence(
    change: Path,
    task_id: str,
    test_id: str,
    phase: str,
    result: str,
    command: str,
    *,
    artifact: str = "",
) -> dict[str, Any]:
    if phase not in EVIDENCE_PHASES:
        raise ChangeError(f"unknown evidence phase: {phase}")
    if result not in {"expected_failure", "passed", "failed"}:
        raise ChangeError(f"unknown evidence result: {result}")
    path = change / "evidence.json"
    payload = load_json(path, default={"version": 1, "entries": []})
    entries = payload.setdefault("entries", [])
    entry = {
        "id": f"EVID-{len(entries) + 1:03d}",
        "task_id": task_id,
        "test_id": test_id,
        "phase": phase,
        "result": result,
        "command": command,
        "artifact": artifact,
        "recorded_at": _now(),
    }
    entries.append(entry)
    write_json(path, payload)
    return entry


def check_evidence(change: Path) -> dict[str, Any]:
    tasks = check_plan(change)
    payload = load_json(change / "evidence.json")
    entries = payload.get("entries", [])
    for task_id, task in tasks.items():
        if task.get("status") != "verified":
            raise ChangeError(f"{task_id} is not verified")
        for test_id in _task_test_ids(task):
            matching = [
                entry for entry in entries
                if entry.get("task_id") == task_id and entry.get("test_id") == test_id
            ]
            phases = [entry.get("phase") for entry in matching]
            if phases != EVIDENCE_PHASES:
                raise ChangeError(f"evidence phases for {task_id}/{test_id} are incomplete or unordered")
            if matching[0].get("result") != "expected_failure":
                raise ChangeError(f"red evidence for {task_id}/{test_id} must be an expected failure")
            if any(entry.get("result") != "passed" for entry in matching[1:]):
                raise ChangeError(f"green evidence failed for {task_id}/{test_id}")
    return payload


def wiki_diff(root: Path, change: Path) -> tuple[Path, Path]:
    metadata = load_json(change / "change.json")
    developer = str(metadata["developer"])
    change_id = str(metadata["id"])
    base = workspace(root, developer, change_id) / "wiki-base"
    wiki = root.resolve() / "docs" / "wiki"
    relative_paths = {
        path.relative_to(base) for path in base.rglob("*.md")
    } | {
        path.relative_to(wiki) for path in wiki.rglob("*.md")
    }
    semantic: list[str] = ["# Wiki Diff", ""]
    patch_lines: list[str] = []
    changed = 0
    for relative in sorted(relative_paths, key=lambda value: value.as_posix()):
        before_path = base / relative
        after_path = wiki / relative
        before = before_path.read_text(encoding="utf-8") if before_path.exists() else ""
        after = after_path.read_text(encoding="utf-8") if after_path.exists() else ""
        if before == after:
            continue
        changed += 1
        doc_id_match = re.search(r'^id\s*=\s*"([^"]+)"', after or before, re.MULTILINE)
        doc_id = doc_id_match.group(1) if doc_id_match else relative.as_posix()
        before_headings = set(re.findall(r"^#{1,6}\s+(.+)$", before, re.MULTILINE))
        after_headings = set(re.findall(r"^#{1,6}\s+(.+)$", after, re.MULTILINE))
        semantic.extend(
            [
                f"## {doc_id}",
                "",
                f"- 文件: `docs/wiki/{relative.as_posix()}`",
                f"- 新增章节: {', '.join(sorted(after_headings - before_headings)) or '无'}",
                f"- 删除章节: {', '.join(sorted(before_headings - after_headings)) or '无'}",
                "",
            ]
        )
        patch_lines.extend(
            difflib.unified_diff(
                before.splitlines(),
                after.splitlines(),
                fromfile=f"a/docs/wiki/{relative.as_posix()}",
                tofile=f"b/docs/wiki/{relative.as_posix()}",
                lineterm="",
            )
        )
    if changed == 0:
        semantic.extend(["## 无正文变化", "", "Wiki 正文未发生变化。", ""])
    diff_path = change / "wiki-diff.md"
    patch_path = change / "wiki.patch"
    diff_path.write_text("\n".join(semantic).rstrip() + "\n", encoding="utf-8")
    patch_path.write_text("\n".join(patch_lines).rstrip() + ("\n" if patch_lines else ""), encoding="utf-8")
    return diff_path, patch_path


def verify_wiki(root: Path, change: Path) -> None:
    try:
        check_docs(root)
    except DocsError as exc:
        raise ChangeError(str(exc)) from exc
    for name in ("wiki-diff.md", "wiki.patch"):
        if not (change / name).is_file():
            raise ChangeError(f"missing Wiki artifact: {name}")


def close_change(root: Path, change_id: str, developer: str, *, year: int | None = None) -> Path:
    root = root.resolve()
    change = active_change(root, change_id)
    _, status = _status(root, change_id, developer)
    if status.get("stage") != "close":
        raise ChangeError("change must pass the close stage gate before archiving")
    check_scope(change)
    check_plan(change)
    check_evidence(change)
    verify_wiki(root, change)
    for noise in (change / "logs", change / "journal.md"):
        if noise.is_dir():
            shutil.rmtree(noise)
        elif noise.exists():
            noise.unlink()
    archive = root / "docs" / "changes" / "archive" / str(year or datetime.now().year) / change_id
    if archive.exists():
        raise ChangeError(f"archive already exists: {archive}")
    archive.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(change), str(archive))
    return archive
