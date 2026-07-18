from __future__ import annotations

import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parents[1]


class SkillContractTests(unittest.TestCase):
    def test_scope_confirmation_workflow_is_documented_without_hashing(self) -> None:
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        commands = (SKILL / "references" / "commands.md").read_text(encoding="utf-8")
        artifacts = (SKILL / "references" / "artifacts.md").read_text(
            encoding="utf-8"
        )
        prompt = (SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8")
        source = (SKILL / "index.ts").read_text(encoding="utf-8")
        review = (SKILL / "references" / "code-review.md").read_text(encoding="utf-8")
        for value in (skill, commands):
            self.assertIn("confirm-chain", value)
            self.assertIn("confirm-boundaries", value)
        self.assertIn('"context"', artifacts)
        self.assertIn('"files"', artifacts)
        self.assertIn('"confirmations"', artifacts)
        self.assertIn("review.md", artifacts)
        self.assertNotIn("every chain node against every required boundary", skill)
        self.assertIn("scope view", skill)
        self.assertIn("scope view", commands)
        self.assertIn("ask exactly one question", skill.lower())
        self.assertIn("do not force an `input -> process -> output` taxonomy", skill.lower())
        self.assertNotIn("complete per-node category coverage", commands)
        self.assertIn("current material unresolved choice", skill.lower())
        self.assertIn("one question per turn", prompt.lower())
        self.assertIn('const reviewAgent = "reviewer";', source)
        self.assertIn("implementation-only", source)
        self.assertIn("separate OMP task call", source)
        self.assertIn("reserved for independent CR", source)
        self.assertIn("--cr-agent", source)
        self.assertIn("dfs-cr-agent", source)
        self.assertIn("cr_agent", source)
        self.assertIn("cr_agent", artifacts)
        self.assertIn('CR_AGENT_SELECTION_ENTRY', source)
        self.assertIn('Choose CR agent', source)
        self.assertIn('develop-from-spec-cr-agent', source)
        for agent_name in ("reviewer", "scout", "librarian"):
            self.assertIn(agent_name, source)
        for value in (skill, commands, review):
            self.assertIn("requirements", value.lower())
            self.assertIn("boundaries", value.lower())
            self.assertIn("functionality", value.lower())
            self.assertIn("correctness", value.lower())
        self.assertIn("CHANGES_REQUESTED", review)
        self.assertIn("review.md", review)


if __name__ == "__main__":
    unittest.main()
