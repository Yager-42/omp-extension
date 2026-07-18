# Change Artifact Contract

Keep every Markdown and JSON file semantically coherent. Split at a meaningful boundary when that improves navigation; artifact length is not a validation gate.

## Durable Layout

```text
docs/changes/active/<change-id>/
  change.json
  requirements.md
  scope.json
  plan.json
  traceability.json
  evidence.json
  review.md
  wiki-diff.md
  wiki.patch
```

Archive the same compact set under `docs/changes/archive/<year>/<change-id>/`. Generate `review.md` during execute after the latest reviewer pass; generate `wiki-diff.md` and `wiki.patch` only during documentation. `review.md` contains the latest CR verdict, per-area coverage, findings, dispositions, and reviewer evidence. Machine-state JSON files are not additional prose documents.

`change.json` stores the selected implementation `agent`, independent CR `cr_agent`, and implementation `model` when explicitly configured. A missing `cr_agent` on a legacy Change resolves to the default `reviewer` during resume.

## Requirements

Write requirement headings as `## REQ-... <title>`. State externally observable behavior, constraints, compatibility, and acceptance without implementation uncertainty.

## Scope

`scope.json` is internal persistence for the conversation; the user reviews the rendered `scope view` output, not this file. Use this shape:

```json
{
  "flows": [{"id": "FLOW-001", "title": "...", "nodes": ["NODE-001"]}],
  "nodes": [{"id": "NODE-001", "description": "..."}],
  "boundaries": [
    {
      "id": "BOUND-001",
      "category": "compatibility",
      "node_refs": ["NODE-001", "NODE-002"],
      "edge_refs": ["NODE-001->NODE-002"],
      "decision": "...",
      "reason": "..."
    }
  ],
  "open_questions": [
    {"id": "Q-001", "status": "open|resolved", "question": "...", "decision": "..."}
  ],
  "confirmations": {"chain": false, "boundaries": false}
}
```

Flow and Node content are semantic: do not invent an input/process/output taxonomy or artificial `kind` values. Set `confirmations.chain` only after presenting the rendered ordered Flow/Node chain and receiving an affirmative user response. Record only material decisions; `boundaries` may be empty. Ask and resolve one material question at a time. Set `confirmations.boundaries` after the user confirms the rendered decisions or confirms that none exist. `boundary_coverage` may appear in legacy Changes but is not required for new ones.

## Plan Task

Keep each task short. Include these required fields:

```json
{
  "id": "TASK-001",
  "context": {
    "requirements": ["REQ-001"],
    "flows": ["FLOW-001"],
    "nodes": ["NODE-001"],
    "wiki": ["wiki.system"],
    "code": ["backend/api.py::create_task"]
  },
  "goal": "...",
  "depends_on": [],
  "boundary_refs": ["BOUND-001"],
  "files": {
    "modify": ["backend/api.py"],
    "add": ["backend/tests/test_api.py"]
  },
  "tests": [
    {"id": "TEST-001", "level": "unit", "method": "..."},
    {"id": "TEST-002", "level": "flow", "method": "..."}
  ],
  "evidence": ["focused tests pass", "business flow passes"],
  "acceptance": ["Given ... When ... Then ..."],
  "status": "red|green-unit|green-flow|regression|verified"
}
```

`boundary_refs` may be empty when the task is not constrained by a material boundary. `evidence` lists required proof, not results; commands, outcomes, and artifacts are written to `evidence.json` during execution. Legacy expanded Task files remain readable but must not be used as the template for new Changes.

Keep tasks together in `plan.json` by default:

```json
{"version": 2, "tasks": [{"id": "TASK-001", "...": "..."}]}
```

Split the aggregate Plan at task boundaries only when it becomes unwieldy, and keep `plan/index.json` as refs:

```json
{
  "version": 1,
  "tasks": [{"id": "TASK-001", "ref": "tasks/TASK-001.json"}]
}
```

## Traceability

Represent each complete path explicitly:

```json
{
  "chains": [
    {
      "requirement": "REQ-001",
      "flow": "FLOW-001",
      "nodes": ["NODE-001"],
      "boundaries": ["BOUND-001"],
      "tasks": ["TASK-001"],
      "tests": ["TEST-001"],
      "code": ["backend/api/__init__.py"],
      "wiki": ["wiki.http-sse"]
    }
  ]
}
```

Do not omit an intermediate link. Add another chain when a requirement has materially different flows or consumers.

## Evidence

Record five entries per planned test in exact order:

```text
red(expected_failure)
green-unit(passed)
green-flow(passed)
regression(passed)
verified(passed)
```

Record the actual command and an optional durable artifact path. Keep raw stdout and journals in ignored workspace `logs/` paths.

## Wiki Manifest

Keep semantic content in Markdown. Store operational metadata in `docs/manifest.json`:

```json
{
  "version": 1,
  "documents": {
    "wiki.http-sse": {
      "status": "current",
      "source_ranges": ["backend/api/__init__.py:1-400"],
      "test_ranges": ["backend/tests/test_api_task_lifecycle.py"]
    }
  },
  "relations": [
    {"from": "wiki.http-sse", "to": "wiki.transcript", "type": "depends_on"}
  ]
}
```

Use acyclic directional relations; reference only known document or heading node IDs.
