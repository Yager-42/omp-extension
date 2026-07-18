---
name: develop-from-spec
description: Drive traceable project changes through user-confirmed data-flow and material boundary decisions, task-DAG planning, TDD implementation, evidence verification, PageIndex-style Wiki updates, archival, and cross-session resume. Use for CompetitorLens feature work, bug fixes, API or persistence changes, cross-module work, architecture changes, or any request that should produce a durable spec and evidence trail.
---

# Develop From Spec

Use the repository's Wiki and CodeGraph as navigation layers, then treat source, tests, and runtime results as final facts. Maintain the trace chain `REQ -> FLOW/NODE -> BOUNDARY -> TASK -> TEST -> CODE -> WIKI` throughout the change.

## Start Or Resume

Set the command once from the repository root:

```bash
python .omp/extensions/develop-from-spec/scripts/specctl.py
```

Run `specctl doctor` before starting a new change. Resume an existing change with:

```bash
specctl change resume <change-id> --developer <name>
specctl change status <change-id> --developer <name>
```

Create a change only after checking for an active one:

```bash
specctl change new <change-id> --title "<title>" --developer <name> --agent <implementation-agent> --cr-agent <cr-agent> [--model <model>]
```

Use `--compact` only for a single-module change that does not cross API, persistence, concurrency, security, or architecture boundaries. Still record acceptance evidence and a Wiki impact decision.

The OMP extension exposes `/develop-from-spec`, `/develop-from-spec-model`, `/develop-from-spec-cr-agent`, and `/specctl`. The implementation agent is selected with `--agent <omp-agent>` or `--dfs-agent <omp-agent>` and defaults to `task`; the CR agent is selected independently with `--cr-agent <omp-agent>` or `--dfs-cr-agent <omp-agent>` and defaults to the read-only `reviewer` agent. On extension activation it asks for the implementation model and then the CR agent from the safe read-only choices; rerun `/develop-from-spec-cr-agent` to change it. Flags bypass the corresponding picker. Use `--agent self` only for implementation in the current session; CR remains separate. The selected implementation model is applied through `task.agentModelOverrides.task`, and both agent selections are persisted in the session and a newly created Change's `change.json`.

Read [commands.md](references/commands.md) when invoking an unfamiliar `specctl` command. Read [artifacts.md](references/artifacts.md) before editing Change JSON. Read [scope-and-boundaries.md](references/scope-and-boundaries.md) during `scope`. Read [code-review.md](references/code-review.md) before `execute` and follow its independent reviewer gate.

## Discover

Run all code discovery through the graph wrapper. Every wrapper query performs freshness checking, `codegraph sync .`, file-set comparison, and full reindex when required.

```bash
specctl docs describe
specctl docs tree
specctl docs read <node-id>
specctl graph explore <query>
specctl graph node <symbol-or-file>
specctl graph impact <symbol>
specctl graph affected <files...>
```

Stop discovery if CodeGraph is unavailable or cannot rebuild. Do not silently replace it with filesystem search. Use `rg` only inside files selected by CodeGraph, for exact text verification.

Inventory existing behavior, tests, public contracts, architecture ownership, reusable assets, and implementation gaps. Advance to `scope` only after the facts are sourced:

```bash
specctl change status <change-id> --developer <name> --stage scope
```

## Scope

First model the complete path required by the request: from the initiating trigger through the behavior and state it changes to every relevant consumer or observable result. Do not force an `input -> process -> output` taxonomy; choose the representation that best explains this change. Give every persisted Flow and Node a stable ID, reject orphan nodes, and keep implementation detail out unless it changes behavior.

Scope is a conversation, not a JSON editing exercise:

1. Present one proposed complete chain in plain language, with the repository facts and explicit exclusions that support it. If alternatives or unknowns remain, ask exactly one question in the current turn. Include the recommended answer, the concrete tradeoff, and the affected part of the chain.
2. Wait for the user's answer. Persist only that answer or decision, then ask the next single question. Never dump a batch of flow or boundary questions, and never ask the user to edit `scope.json`.
3. Once the chain has no blocking uncertainty, render it with `specctl scope view <change-id>` and show the Mermaid diagram plus ordered-node table in the conversation. Ask one direct chain confirmation question. After an affirmative response, run:

```bash
specctl scope confirm-chain <change-id>
```

Only after chain confirmation, walk the confirmed chain in order. For each concrete material boundary, show its context, affected nodes or edges, options, recommendation, and impact, then ask that one question and wait for the answer before continuing. Use code, tests, Wiki, CodeGraph, and project conventions to settle routine engineering details yourself. Do not create a node/category matrix or ask the user to confirm generic checks.

Record a `BOUND-...` item only when a concrete decision constrains one or more nodes or edges. Ask the user only when multiple reasonable choices remain, they change business semantics, public contracts, scope, data models, security, or irreversible behavior, and no safe reversible default can be derived. Put only the current material unresolved choice in `open_questions`; resolve it before presenting the next one. A Change may have no material boundary decisions.

When all material boundary questions are resolved, run `specctl scope view <change-id>` again and show the final flow diagram/table, recorded boundary decisions, and explicit exclusions. Ask one final boundary confirmation question. After an affirmative response, run:

```bash
specctl scope confirm-boundaries <change-id>
```

Never infer either confirmation from code or silence. When Flow or Node content changes, reset both confirmations. When a material Boundary changes, reset boundary confirmation. If no material boundary exists, explicitly state that conclusion and ask for boundary confirmation without manufacturing records. Compact changes follow the same confirmation order.

Run:

```bash
specctl scope check <change-id>
specctl change status <change-id> --developer <name> --stage plan
```

## Plan

Create a dependency DAG of short, independently executable tasks in `plan.json`. Every task contains only: `context`, `goal`, `depends_on`, `boundary_refs`, `files`, `tests`, `evidence`, `acceptance`, and execution `status`. Context points to the relevant requirements, flows, nodes, Wiki nodes, and CodeGraph-selected symbols. Tests state the unit and business-flow method. Evidence states what proof must be produced; actual commands and results belong in `evidence.json`.

Do not repeat global architecture, generic engineering checklists, inferred gaps, conflicts, or Wiki impact in every task. Add optional notes only when a task has an exceptional local constraint that cannot be recovered from its references.

Update `traceability.json` with complete chains. Keep the aggregate Plan in `plan.json` while it remains coherent; when it becomes unwieldy, split at semantic task boundaries into `plan/index.json` and `plan/tasks/`. Never split task content mechanically. Validate before execution:

```bash
specctl plan check <change-id>
specctl plan context <change-id> <task-id>
specctl change status <change-id> --developer <name> --stage execute
```

Use only the context package for the active task plus directly required source selected through CodeGraph. Update the Plan before performing work that was not planned.

## Execute

Drive each planned task through this sequence:

```text
implementation task -> independent CR reviewer -> repair/re-review -> verify
```

The selected implementation agent (`task` by default, or `self` when explicitly requested) is write-capable and implementation-only. It adds or updates the focused tests, implements the smallest coherent change, runs the relevant tests, and reports its diff and observed results. It must not review its own work or issue a CR approval.

After implementation, the main session MUST start a separate OMP task with the selected CR agent (`reviewer` by default; override with `--cr-agent` or `--dfs-cr-agent`). The reviewer is read-only and receives the requirements, rendered `scope view`, confirmed boundaries and exclusions, Plan/task context, diff, tests, and evidence. It reviews requirements/traceability, scope and boundaries, functionality, correctness/invariants, tests/evidence, regression/compatibility, security, concurrency/recovery, and observability/documentation as applicable. The full matrix and required verdict format are in [code-review.md](references/code-review.md).

The reviewer returns `APPROVE` or `CHANGES_REQUESTED` with per-area coverage and severity-tagged findings (`Blocker`, `Major`, `Minor`, `Note`). The main session must route every repair back to the implementation role, never treat an implementation summary as CR, and start a new reviewer pass after any repair that affects the reviewed scope. Do not enter `verify`, `document`, or `close` while CR is unresolved.

Record implementation tests, the reviewer output, repairs, and re-review results as observed evidence; persist the latest CR verdict and coverage in `docs/changes/active/<change-id>/review.md`.

```bash
specctl evidence record <change-id> --task TASK-... --test TEST-... \
  --phase <expected_failure|green-unit|green-flow|regression|verified> \
  --result <expected_failure|passed|failed> --command "<command>"
```

Do not record invented commands, results, or CR approvals. Keep raw logs in ignored `logs/` paths and store only useful evidence summaries.

## Verify

Before entering `verify`, require an independent reviewer `APPROVE`, complete coverage of applicable CR areas, and explicit dispositions for every non-Note finding. A new implementation diff invalidates approval for the affected scope. Then run `specctl graph affected` for changed source files and execute the returned tests. Add integration, build, deployment, browser, or compatibility checks in proportion to the blast radius.

```bash
specctl evidence check <change-id>
specctl change status <change-id> --developer <name> --stage verify
```

Resolve every failed check before proceeding. Advance to `document` only after implementation, independent CR, evidence, and regression checks agree.

## Document

Update Wiki Markdown from the actual implementation, in Chinese. Keep code symbols, commands, schema fields, and stable IDs in English. Update `docs/manifest.json` source/test ranges and typed relations, then regenerate and verify indexes:

```bash
specctl docs build
specctl docs check
specctl wiki diff <change-id>
specctl wiki verify <change-id>
specctl change status <change-id> --developer <name> --stage document
```

Treat Markdown as the content source of truth. Commit generated `docs/index.json`, `docs/index.md`, and index shards. Split Markdown, JSON, and Skill references only at semantic boundaries when that improves navigation; there is no line-count gate.

## Close

Confirm final requirements, decisions, task DAG, traceability, TDD evidence, independent CR `APPROVE` and `review.md`, acceptance, and Wiki Diff. Advance through the final gate and archive:

```bash
specctl change status <change-id> --developer <name> --stage close
specctl change close <change-id> --developer <name>
```

Keep compact `resume.md` and `status.json` in the developer workspace. Remove journals, raw logs, and generated task contexts from durable artifacts.

## Failure Rules

- Stop boundary analysis until the user confirms the chain.
- Stop before `plan` until the user confirms the material boundary decisions, or confirms that none exist.
- Stop before `plan` when a blocking question is unresolved.
- Never treat an implementation agent's self-review, summary, or test report as CR; CR must come from a separate `task` call with `agent: "reviewer"`.
- Stop before `verify`, `document`, or `close` when reviewer coverage, verdict, or finding dispositions are incomplete.
- Require a fresh reviewer pass after repairs that affect the reviewed scope.
- Stop code discovery when CodeGraph fails closed.
- Reject missing or cyclic trace relationships instead of guessing.
- Reject stale generated indexes.
- Do not encode uncertainty in code paths or field access.
- Do not close a change with incomplete evidence or Wiki artifacts.
