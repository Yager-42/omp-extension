from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from specctl_core.changes import (  # noqa: E402
    ChangeError,
    build_context,
    check_evidence,
    check_plan,
    check_scope,
    close_change,
    new_change,
    record_evidence,
    transition_change,
    wiki_diff,
)
from specctl_core.docs import DocsError, build_docs, check_docs, read_node  # noqa: E402
from specctl_core.graph import GraphError, ensure_graph  # noqa: E402
from specctl_core.cli import _parser, run  # noqa: E402


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_doc(
    root: Path,
    name: str,
    doc_id: str,
    title: str,
    summary: str,
    body: str,
    *,
    parent: str = "",
) -> Path:
    path = root / "docs" / "wiki" / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "+++\n"
        f'id = "{doc_id}"\n'
        f'title = "{title}"\n'
        f'summary = "{summary}"\n'
        f'parent = "{parent}"\n'
        'status = "current"\n'
        "+++\n\n"
        f"# {title}\n\n{body}\n",
        encoding="utf-8",
    )
    return path


def base_manifest() -> dict:
    return {"version": 1, "documents": {}, "relations": []}


class DocsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        write_json(self.root / "docs" / "manifest.json", base_manifest())

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_build_is_deterministic_sharded_and_reads_exact_section(self) -> None:
        write_doc(
            self.root,
            "system",
            "wiki.system",
            "系统上下文",
            "系统边界与参与者。",
            "## 参与者\n\n用户和 Agent。\n\n## 边界\n\nHTTP 与 SQLite。",
        )
        first = build_docs(self.root)
        index_before = (self.root / "docs" / "index.json").read_bytes()
        second = build_docs(self.root)

        self.assertEqual(first.warnings, second.warnings)
        self.assertEqual(index_before, (self.root / "docs" / "index.json").read_bytes())
        root_index = json.loads(index_before)
        self.assertEqual([node["node_id"] for node in root_index["nodes"]], ["wiki.system"])
        self.assertEqual(root_index["nodes"][0]["nodes"], [])
        self.assertTrue(root_index["nodes"][0]["ref"].startswith("indexes/"))
        section = read_node(self.root, "wiki.system#参与者")
        self.assertEqual(section, "## 参与者\n\n用户和 Agent。")

    def test_accepts_long_documents(self) -> None:
        path = write_doc(self.root, "long", "wiki.long", "长文档", "不限制行数。", "ok")
        path.write_text("\n".join(path.read_text(encoding="utf-8").splitlines() + ["line"] * 612) + "\n", encoding="utf-8")
        result = build_docs(self.root)
        self.assertEqual(result.warnings, [])
        self.assertTrue((self.root / "docs" / "index.json").is_file())

    def test_rejects_orphans_broken_relations_and_relation_cycles(self) -> None:
        write_doc(self.root, "child", "wiki.child", "子文档", "孤儿。", "body", parent="wiki.missing")
        with self.assertRaisesRegex(DocsError, "parent"):
            build_docs(self.root)

        (self.root / "docs" / "wiki" / "child.md").unlink()
        write_doc(self.root, "a", "wiki.a", "A", "A。", "body")
        write_doc(self.root, "b", "wiki.b", "B", "B。", "body")
        manifest = base_manifest()
        manifest["relations"] = [
            {"from": "wiki.a", "to": "wiki.b", "type": "depends_on"},
            {"from": "wiki.b", "to": "wiki.a", "type": "depends_on"},
        ]
        write_json(self.root / "docs" / "manifest.json", manifest)
        with self.assertRaisesRegex(DocsError, "cycle"):
            build_docs(self.root)

        manifest["relations"] = [{"from": "wiki.a", "to": "wiki.missing", "type": "tests"}]
        write_json(self.root / "docs" / "manifest.json", manifest)
        with self.assertRaisesRegex(DocsError, "unknown"):
            build_docs(self.root)

    def test_source_changes_do_not_require_document_rebuild(self) -> None:
        source = self.root / "backend" / "sample.py"
        source.parent.mkdir(parents=True)
        source.write_text("VALUE = 1\n", encoding="utf-8")
        write_doc(self.root, "a", "wiki.a", "A", "A。", "body")
        manifest = base_manifest()
        manifest["documents"] = {
            "wiki.a": {"status": "current", "source_ranges": ["backend/sample.py:1-1"], "test_ranges": []}
        }
        write_json(self.root / "docs" / "manifest.json", manifest)
        build_docs(self.root)
        check_docs(self.root)

        built_manifest = json.loads(
            (self.root / "docs" / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            built_manifest["documents"]["wiki.a"],
            {
                "status": "current",
                "source_ranges": ["backend/sample.py:1-1"],
                "test_ranges": [],
            },
        )

        source.write_text("VALUE = 2\n", encoding="utf-8")
        check_docs(self.root)


class ChangeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        write_json(self.root / "docs" / "manifest.json", base_manifest())
        write_doc(self.root, "system", "wiki.system", "系统", "系统。", "## API\n\n旧契约。")
        build_docs(self.root)
        self.change = new_change(self.root, "task-lifecycle-v2", "codex", "任务生命周期契约")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_new_change_persists_agent_and_cr_selection(self) -> None:
        selected = new_change(
            self.root,
            "selected-agent",
            "codex",
            "Selectable implementation and CR agents",
            agent="task",
            cr_agent="reviewer",
            model="provider/model",
        )
        metadata = json.loads((selected / "change.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["agent"], "task")
        self.assertEqual(metadata["cr_agent"], "reviewer")
        self.assertEqual(metadata["model"], "provider/model")
    def test_cli_new_accepts_cr_agent(self) -> None:
        args = _parser().parse_args([
            "--root", str(self.root), "change", "new", "cli-cr-agent",
            "--title", "CLI CR agent", "--developer", "codex",
            "--agent", "task", "--cr-agent", "reviewer",
        ])
        run(args)
        metadata = json.loads(
            (self.root / "docs" / "changes" / "active" / "cli-cr-agent" / "change.json").read_text(encoding="utf-8")
        )
        self.assertEqual(metadata["cr_agent"], "reviewer")


    def _valid_scope(self) -> dict:
        return {
            "flows": [{"id": "FLOW-001", "title": "task flow", "nodes": ["NODE-001"]}],
            "nodes": [{"id": "NODE-001", "kind": "input", "description": "request"}],
            "boundaries": [{
                "id": "BOUND-001",
                "category": "compatibility",
                "node_refs": ["NODE-001"],
                "decision": "preserve the public contract",
            }],
            "boundary_coverage": [],
            "open_questions": [],
            "confirmations": {"chain": True, "boundaries": True},
        }
    def _valid_plan(self) -> None:
        write_json(self.change / "scope.json", self._valid_scope())
        task = {
            "id": "TASK-001",
            "context": {
                "requirements": ["REQ-001"],
                "flows": ["FLOW-001"],
                "nodes": ["NODE-001"],
                "wiki": ["wiki.system"],
                "code": ["backend/api.py"],
            },
            "goal": "implement the contract",
            "depends_on": [],
            "boundary_refs": ["BOUND-001"],
            "files": {"modify": ["backend/api.py"], "add": []},
            "tests": [{"id": "TEST-001", "level": "flow", "method": "API lifecycle"}],
            "acceptance": ["the lifecycle is replayable"],
            "evidence": ["flow test passes"],
            "status": "verified",
        }
        write_json(self.change / "plan" / "tasks" / "TASK-001.json", task)
        write_json(self.change / "plan" / "index.json", {"version": 1, "tasks": [{"id": "TASK-001", "ref": "tasks/TASK-001.json"}]})
        write_json(
            self.change / "traceability.json",
            {"chains": [{
                "requirement": "REQ-001", "flow": "FLOW-001", "nodes": ["NODE-001"],
                "boundaries": ["BOUND-001"], "tasks": ["TASK-001"], "tests": ["TEST-001"],
                "code": ["backend/api.py"], "wiki": ["wiki.system"],
            }]},
        )
    def test_scope_blocks_unresolved_questions_but_allows_no_boundaries(self) -> None:
        scope = self._valid_scope()
        scope["open_questions"] = [{
            "id": "Q-001", "status": "open", "question": "Change the public contract?"
        }]
        write_json(self.change / "scope.json", scope)
        with self.assertRaisesRegex(ChangeError, "open question"):
            check_scope(self.change)

        scope["open_questions"] = []
        scope["boundaries"] = []
        write_json(self.change / "scope.json", scope)
        check_scope(self.change)
    def test_plan_rejects_dag_cycles_and_missing_trace_links(self) -> None:
        self._valid_plan()
        check_plan(self.change)
        task_path = self.change / "plan" / "tasks" / "TASK-001.json"
        task = json.loads(task_path.read_text(encoding="utf-8"))
        task["depends_on"] = ["TASK-001"]
        write_json(task_path, task)
        with self.assertRaisesRegex(ChangeError, "cycle"):
            check_plan(self.change)

        task["depends_on"] = []
        write_json(task_path, task)
        write_json(self.change / "traceability.json", {"chains": []})
        with self.assertRaisesRegex(ChangeError, "trace"):
            check_plan(self.change)

    def test_compact_plan_enforces_the_minimal_task_contract(self) -> None:
        self._valid_plan()
        task_path = self.change / "plan" / "tasks" / "TASK-001.json"
        task = json.loads(task_path.read_text(encoding="utf-8"))
        write_json(self.change / "plan.json", {"version": 2, "tasks": [task]})
        check_plan(self.change)

        del task["files"]
        write_json(self.change / "plan.json", {"version": 2, "tasks": [task]})
        with self.assertRaisesRegex(ChangeError, "missing field files"):
            check_plan(self.change)

    def test_context_contains_only_referenced_scope_and_traceability(self) -> None:
        self._valid_plan()
        context = build_context(self.change, "TASK-001")
        self.assertEqual(context["task"]["id"], "TASK-001")
        self.assertEqual([item["id"] for item in context["scope"]["nodes"]], ["NODE-001"])
        self.assertEqual(context["scope"]["confirmations"], {"chain": True, "boundaries": True})
        self.assertEqual(context["scope"]["boundary_coverage"], [])
        self.assertEqual(len(context["traceability"]), 1)
        self.assertNotIn("unrelated", json.dumps(context))

    def test_stage_gates_and_evidence_phase_order(self) -> None:
        with self.assertRaisesRegex(ChangeError, "scope"):
            transition_change(self.root, "task-lifecycle-v2", "codex", "plan")
        self._valid_plan()
        transition_change(self.root, "task-lifecycle-v2", "codex", "scope")
        transition_change(self.root, "task-lifecycle-v2", "codex", "plan")
        transition_change(self.root, "task-lifecycle-v2", "codex", "execute")

        phases = ["red", "green-unit", "green-flow", "regression", "verified"]
        results = ["expected_failure", "passed", "passed", "passed", "passed"]
        for phase, result in zip(phases, results, strict=True):
            record_evidence(self.change, "TASK-001", "TEST-001", phase, result, f"run {phase}")
        check_evidence(self.change)

    def test_close_archives_compact_change_and_wiki_diff_has_patch(self) -> None:
        self._valid_plan()
        phases = ["red", "green-unit", "green-flow", "regression", "verified"]
        for index, phase in enumerate(phases):
            record_evidence(
                self.change, "TASK-001", "TEST-001", phase,
                "expected_failure" if index == 0 else "passed", f"run {phase}",
            )
        wiki = self.root / "docs" / "wiki" / "system.md"
        wiki.write_text(wiki.read_text(encoding="utf-8").replace("旧契约", "新契约"), encoding="utf-8")
        build_docs(self.root)
        diff_path, patch_path = wiki_diff(self.root, self.change)
        self.assertIn("wiki.system", diff_path.read_text(encoding="utf-8"))
        self.assertIn("新契约", patch_path.read_text(encoding="utf-8"))

        status_path = self.root / ".project" / "workspaces" / "codex" / "task-lifecycle-v2" / "status.json"
        status = json.loads(status_path.read_text(encoding="utf-8"))
        status["stage"] = "close"
        write_json(status_path, status)
        archive = close_change(self.root, "task-lifecycle-v2", "codex", year=2026)
        self.assertTrue(archive.is_dir())
        self.assertFalse(self.change.exists())
        self.assertFalse((archive / "logs").exists())


class GraphTests(unittest.TestCase):
    def test_missing_codegraph_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(GraphError, "unavailable"):
                ensure_graph(Path(temp), which=lambda _name: None)

    def test_file_mismatch_triggers_full_reindex(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "a.py").write_text("x = 1\n", encoding="utf-8")
            calls: list[list[str]] = []
            files_calls = 0

            def run(command, **_kwargs):
                nonlocal files_calls
                calls.append(list(command))
                if "files" in command:
                    files_calls += 1
                    payload = [] if files_calls == 1 else [{"path": "a.py"}]
                    return subprocess.CompletedProcess(command, 0, json.dumps(payload), "")
                return subprocess.CompletedProcess(command, 0, "", "")

            ensure_graph(root, which=lambda _name: "codegraph", runner=run)
            self.assertTrue(any("index" in call for call in calls))
            self.assertTrue(any("sync" in call for call in calls))


if __name__ == "__main__":
    unittest.main()
