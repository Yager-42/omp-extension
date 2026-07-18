from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from .changes import (
    ChangeError,
    active_change,
    build_context,
    check_evidence,
    check_plan,
    check_scope,
    close_change,
    confirm_scope_boundaries,
    confirm_scope_chain,
    render_scope,
    new_change,
    record_evidence,
    split_plan,
    transition_change,
    verify_wiki,
    wiki_diff,
    workspace,
)
from .common import json_text, load_json
from .docs import DocsError, build_docs, check_docs, describe_docs, read_node, tree_docs
from .graph import GraphError, ensure_graph, graph_query


def _developer(value: str | None) -> str:
    return value or os.environ.get("SPECCTL_DEVELOPER") or os.environ.get("USERNAME") or "developer"


def _print(value: Any) -> None:
    if isinstance(value, (dict, list)):
        sys.stdout.write(json_text(value))
    else:
        print(value)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="specctl", description="CompetitorLens spec workflow controller")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository root")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("check")
    commands.add_parser("doctor")

    docs = commands.add_parser("docs")
    docs_commands = docs.add_subparsers(dest="docs_command", required=True)
    docs_commands.add_parser("build")
    docs_commands.add_parser("check")
    docs_commands.add_parser("describe")
    tree = docs_commands.add_parser("tree")
    tree.add_argument("node_id", nargs="?", default="wiki.root")
    read = docs_commands.add_parser("read")
    read.add_argument("node_id")

    graph = commands.add_parser("graph")
    graph_commands = graph.add_subparsers(dest="graph_command", required=True)
    graph_commands.add_parser("ensure")
    explore = graph_commands.add_parser("explore")
    explore.add_argument("query", nargs="+")
    explore.add_argument("--max-files", type=int, default=8)
    node = graph_commands.add_parser("node")
    node.add_argument("name")
    node.add_argument("--file")
    node.add_argument("--offset", type=int)
    node.add_argument("--limit", type=int)
    impact = graph_commands.add_parser("impact")
    impact.add_argument("symbol")
    impact.add_argument("--depth", type=int, default=2)
    affected = graph_commands.add_parser("affected")
    affected.add_argument("files", nargs="*")
    affected.add_argument("--depth", type=int, default=5)

    change = commands.add_parser("change")
    change_commands = change.add_subparsers(dest="change_command", required=True)
    create = change_commands.add_parser("new")
    create.add_argument("change_id")
    create.add_argument("--title", required=True)
    create.add_argument("--developer")
    create.add_argument("--agent")
    create.add_argument("--cr-agent")
    create.add_argument("--model")
    create.add_argument("--compact", action="store_true")
    status = change_commands.add_parser("status")
    status.add_argument("change_id")
    status.add_argument("--developer")
    status.add_argument("--stage", choices=["discover", "scope", "plan", "execute", "verify", "document", "close"])
    resume = change_commands.add_parser("resume")
    resume.add_argument("change_id")
    resume.add_argument("--developer")
    close = change_commands.add_parser("close")
    close.add_argument("change_id")
    close.add_argument("--developer")
    close.add_argument("--year", type=int)

    scope = commands.add_parser("scope")
    scope_commands = scope.add_subparsers(dest="scope_command", required=True)
    scope_check = scope_commands.add_parser("check")
    scope_view = scope_commands.add_parser("view")
    scope_view.add_argument("change_id")
    scope_check.add_argument("change_id")
    confirm_chain = scope_commands.add_parser("confirm-chain")
    confirm_chain.add_argument("change_id")
    confirm_boundaries = scope_commands.add_parser("confirm-boundaries")
    confirm_boundaries.add_argument("change_id")

    plan = commands.add_parser("plan")
    plan_commands = plan.add_subparsers(dest="plan_command", required=True)
    plan_check = plan_commands.add_parser("check")
    plan_check.add_argument("change_id")
    plan_split = plan_commands.add_parser("split")
    plan_split.add_argument("change_id")
    plan_split.add_argument("source", type=Path)
    context = plan_commands.add_parser("context")
    context.add_argument("change_id")
    context.add_argument("task_id")
    context.add_argument("--output", type=Path)

    evidence = commands.add_parser("evidence")
    evidence_commands = evidence.add_subparsers(dest="evidence_command", required=True)
    evidence_record = evidence_commands.add_parser("record")
    evidence_record.add_argument("change_id")
    evidence_record.add_argument("--task", required=True)
    evidence_record.add_argument("--test", required=True)
    evidence_record.add_argument("--phase", required=True)
    evidence_record.add_argument("--result", required=True)
    evidence_record.add_argument("--command", dest="run_command", required=True)
    evidence_record.add_argument("--artifact", default="")
    evidence_check = evidence_commands.add_parser("check")
    evidence_check.add_argument("change_id")

    wiki = commands.add_parser("wiki")
    wiki_commands = wiki.add_subparsers(dest="wiki_command", required=True)
    wiki_diff_command = wiki_commands.add_parser("diff")
    wiki_diff_command.add_argument("change_id")
    wiki_verify = wiki_commands.add_parser("verify")
    wiki_verify.add_argument("change_id")

    adapter = commands.add_parser("adapter")
    adapter_commands = adapter.add_subparsers(dest="adapter_command", required=True)
    generate = adapter_commands.add_parser("generate")
    generate.add_argument("--platform", choices=["claude", "cursor"], required=True)
    generate.add_argument("--output", type=Path, required=True)
    return parser


def _change(root: Path, change_id: str) -> Path:
    return active_change(root, change_id)


def _doctor(root: Path) -> dict[str, Any]:
    if sys.version_info < (3, 12):
        raise ChangeError("Python 3.12 or newer is required")
    extension = Path(__file__).resolve().parents[2]
    required = [extension / "SKILL.md", extension / "agents" / "openai.yaml", extension / "scripts" / "specctl.py"]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise ChangeError(f"extension installation is incomplete: {missing[0]}")
    check_docs(root)
    ensure_graph(root)
    return {
        "python": sys.version.split()[0],
        "git": shutil.which("git") is not None,
        "codegraph": True,
        "extension": "valid",
        "docs": "valid",
    }


def _check_all(root: Path) -> dict[str, Any]:
    docs_result = check_docs(root)
    checked_changes: list[str] = []
    active_root = root / "docs" / "changes" / "active"
    for change in sorted(path for path in active_root.glob("*") if path.is_dir()):
        check_scope(change)
        check_plan(change)
        metadata = load_json(change / "change.json")
        status_path = workspace(root, str(metadata["developer"]), str(metadata["id"])) / "status.json"
        status = load_json(status_path)
        if status.get("stage") in {"verify", "document", "close"}:
            check_evidence(change)
        if (change / "wiki-diff.md").exists() or (change / "wiki.patch").exists():
            verify_wiki(root, change)
        checked_changes.append(f"active/{change.name}")
    archive_root = root / "docs" / "changes" / "archive"
    for change in sorted(path for path in archive_root.glob("*/*") if path.is_dir()):
        check_scope(change)
        check_plan(change)
        check_evidence(change)
        verify_wiki(root, change)
        checked_changes.append(f"archive/{change.parent.name}/{change.name}")
    extension = Path(__file__).resolve().parents[2]
    skill_text = (extension / "SKILL.md").read_text(encoding="utf-8")
    frontmatter = re.match(r"^---\n(.*?)\n---\n", skill_text, re.DOTALL)
    if frontmatter is None or "name: develop-from-spec" not in frontmatter.group(1):
        raise ChangeError("develop-from-spec SKILL.md has invalid frontmatter")
    if not re.search(r"^description:\s*\S", frontmatter.group(1), re.MULTILINE):
        raise ChangeError("develop-from-spec SKILL.md has no description")
    if not (extension / "agents" / "openai.yaml").is_file():
        raise ChangeError("develop-from-spec agents/openai.yaml is missing")
    return {
        "status": "valid",
        "docs_warnings": docs_result.warnings,
        "changes": checked_changes,
    }


def _graph_arguments(args: argparse.Namespace) -> list[str]:
    if args.graph_command == "explore":
        return ["--max-files", str(args.max_files), *args.query]
    if args.graph_command == "node":
        values = [args.name]
        if args.file:
            values.extend(["--file", args.file])
        if args.offset is not None:
            values.extend(["--offset", str(args.offset)])
        if args.limit is not None:
            values.extend(["--limit", str(args.limit)])
        return values
    if args.graph_command == "impact":
        return ["--depth", str(args.depth), args.symbol]
    return ["--depth", str(args.depth), *args.files]


def _generate_adapter(platform: str, output: Path, root: Path) -> Path:
    skill = Path(__file__).resolve().parents[2]
    template = skill / "assets" / "adapters" / f"{platform}.md.tmpl"
    if not template.is_file():
        raise ChangeError(f"adapter template is missing: {platform}")
    value = template.read_text(encoding="utf-8").replace("{{REPOSITORY_ROOT}}", root.as_posix())
    output = output if output.is_absolute() else root / output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(value, encoding="utf-8")
    return output


def run(args: argparse.Namespace) -> Any:
    root = args.root.resolve()
    if args.command == "check":
        return _check_all(root)
    if args.command == "doctor":
        return _doctor(root)
    if args.command == "docs":
        if args.docs_command == "build":
            result = build_docs(root)
            return {"status": "built", "warnings": result.warnings, "files": [str(path.relative_to(root)) for path in result.files]}
        if args.docs_command == "check":
            result = check_docs(root)
            return {"status": "valid", "warnings": result.warnings}
        if args.docs_command == "describe":
            return describe_docs(root)
        if args.docs_command == "tree":
            return tree_docs(root, args.node_id)
        return read_node(root, args.node_id)
    if args.command == "graph":
        if args.graph_command == "ensure":
            return {"status": "ready", "files": len(ensure_graph(root))}
        return graph_query(root, args.graph_command, _graph_arguments(args))
    if args.command == "change":
        developer = _developer(args.developer)
        if args.change_command == "new":
            return {
                "change": str(
                    new_change(
                        root,
                        args.change_id,
                        developer,
                        args.title,
                        compact=args.compact,
                        agent=args.agent,
                        cr_agent=args.cr_agent,
                        model=args.model,
                    ).relative_to(root)
                )
            }
        if args.change_command == "status":
            if args.stage:
                return transition_change(root, args.change_id, developer, args.stage)
            return load_json(workspace(root, developer, args.change_id) / "status.json")
        if args.change_command == "resume":
            return (workspace(root, developer, args.change_id) / "resume.md").read_text(encoding="utf-8").rstrip()
        return {"archive": str(close_change(root, args.change_id, developer, year=args.year).relative_to(root))}
    if args.command == "scope":
        change = _change(root, args.change_id)
        if args.scope_command == "view":
            return render_scope(change)
        if args.scope_command == "confirm-chain":
            confirm_scope_chain(change)
            return {"status": "confirmed", "part": "chain"}
        if args.scope_command == "confirm-boundaries":
            confirm_scope_boundaries(change)
            return {"status": "confirmed", "part": "boundaries"}
        check_scope(change)
        return {"status": "valid"}
    if args.command == "plan":
        change = _change(root, args.change_id)
        if args.plan_command == "check":
            return {"status": "valid", "tasks": sorted(check_plan(change))}
        if args.plan_command == "split":
            return {"tasks": [str(path.relative_to(root)) for path in split_plan(change, args.source)]}
        context = build_context(change, args.task_id)
        if args.output:
            output = args.output if args.output.is_absolute() else root / args.output
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json_text(context), encoding="utf-8")
            return {"context": str(output.relative_to(root))}
        return context
    if args.command == "evidence":
        change = _change(root, args.change_id)
        if args.evidence_command == "record":
            return record_evidence(
                change, args.task, args.test, args.phase, args.result, args.run_command, artifact=args.artifact
            )
        check_evidence(change)
        return {"status": "valid"}
    if args.command == "wiki":
        change = _change(root, args.change_id)
        if args.wiki_command == "diff":
            diff, patch = wiki_diff(root, change)
            return {"diff": str(diff.relative_to(root)), "patch": str(patch.relative_to(root))}
        verify_wiki(root, change)
        return {"status": "valid"}
    if args.command == "adapter":
        return {"adapter": str(_generate_adapter(args.platform, args.output, root).relative_to(root))}
    raise ChangeError(f"unsupported command: {args.command}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        _print(run(args))
        return 0
    except (ChangeError, DocsError, GraphError, FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(f"specctl: {exc}", file=sys.stderr)
        return 1
