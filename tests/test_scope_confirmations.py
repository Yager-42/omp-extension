from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from specctl_core.changes import ChangeError, check_scope, new_change  # noqa: E402
from specctl_core.cli import _parser, run  # noqa: E402
from specctl_core.common import load_json, write_json  # noqa: E402


class ScopeConfirmationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.change = new_change(
            self.root, "scope-gates", "codex", "Scope confirmation gates"
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _run_scope(self, command: str) -> dict:
        args = _parser().parse_args(
            ["--root", str(self.root), "scope", command, "scope-gates"]
        )
        return run(args)

    def _chain(self) -> dict:
        return {
            "flows": [
                {
                    "id": "FLOW-001",
                    "title": "request to output",
                    "nodes": ["NODE-001", "NODE-002"],
                }
            ],
            "nodes": [
                {"id": "NODE-001", "kind": "input", "description": "request"},
                {"id": "NODE-002", "kind": "output", "description": "response"},
            ],
            "boundaries": [],
            "boundary_coverage": [],
            "open_questions": [],
            "confirmations": {"chain": False, "boundaries": False},
        }

    def _material_boundary(self, scope: dict) -> None:
        scope["boundaries"] = [
            {
                "id": "BOUND-001",
                "category": "compatibility",
                "node_refs": ["NODE-001", "NODE-002"],
                "decision": "Preserve the existing response shape",
            }
        ]

    def test_cli_requires_chain_then_allows_no_material_boundaries(self) -> None:
        initial = load_json(self.change / "scope.json")
        self.assertEqual(
            initial["confirmations"], {"chain": False, "boundaries": False}
        )
        self.assertEqual(initial["boundary_coverage"], [])

        scope = self._chain()
        write_json(self.change / "scope.json", scope)
        with self.assertRaisesRegex(ChangeError, "chain confirmation"):
            self._run_scope("confirm-boundaries")

        self.assertEqual(
            self._run_scope("confirm-chain"),
            {"status": "confirmed", "part": "chain"},
        )
        self.assertEqual(
            self._run_scope("confirm-boundaries"),
            {"status": "confirmed", "part": "boundaries"},
        )
        check_scope(self.change)

        self._run_scope("confirm-chain")
        self._run_scope("confirm-boundaries")
        self.assertEqual(
            load_json(self.change / "scope.json")["confirmations"],
            {"chain": True, "boundaries": True},
        )
    def test_scope_view_renders_mermaid_and_tables(self) -> None:
        scope = self._chain()
        for node in scope["nodes"]:
            node.pop("kind")
        self._material_boundary(scope)
        scope["open_questions"] = [{
            "id": "Q-001",
            "status": "open",
            "question": "Keep the public response shape?",
        }]
        write_json(self.change / "scope.json", scope)
        scope["flows"].append(dict(scope["flows"][0]))
        scope["nodes"][1]["description"] = "x" * 120
        write_json(self.change / "scope.json", scope)

        rendered = self._run_scope("view")
        self.assertIn("flowchart LR", rendered)
        self.assertIn("NODE-001: request", rendered)
        self.assertIn("| BOUND-001 (compatibility) | NODE-001, NODE-002 |", rendered)
        self.assertIn("Q-001: Keep the public response shape?", rendered)
        self.assertIn("Chain confirmation: pending", rendered)
        self.assertEqual(rendered.count('NODE_001["'), 1)
        self.assertIn("x" * 93 + "...", rendered)

    def test_only_actual_boundary_references_are_validated(self) -> None:
        scope = self._chain()
        scope["confirmations"]["chain"] = True
        self._material_boundary(scope)
        scope["boundary_coverage"] = [{
            "node_id": "NODE-001",
            "boundary_refs": ["BOUND-999"],
        }]
        write_json(self.change / "scope.json", scope)
        with self.assertRaisesRegex(ChangeError, "unknown boundary"):
            self._run_scope("confirm-boundaries")

        scope["boundary_coverage"] = []
        write_json(self.change / "scope.json", scope)
        self._run_scope("confirm-boundaries")

    def test_unresolved_material_question_blocks_confirmation(self) -> None:
        scope = self._chain()
        scope["confirmations"]["chain"] = True
        scope["open_questions"] = [{
            "id": "Q-001", "status": "open", "question": "Change the public shape?"
        }]
        write_json(self.change / "scope.json", scope)
        with self.assertRaisesRegex(ChangeError, "open question"):
            self._run_scope("confirm-boundaries")

    def test_chain_rejects_orphan_and_duplicate_nodes(self) -> None:
        scope = self._chain()
        scope["nodes"].append(
            {"id": "NODE-003", "kind": "orphan", "description": "unused"}
        )
        write_json(self.change / "scope.json", scope)
        with self.assertRaisesRegex(ChangeError, "orphan"):
            self._run_scope("confirm-chain")

        scope = self._chain()
        scope["nodes"].append(dict(scope["nodes"][0]))
        write_json(self.change / "scope.json", scope)
        with self.assertRaisesRegex(ChangeError, "duplicate node"):
            self._run_scope("confirm-chain")


if __name__ == "__main__":
    unittest.main()
