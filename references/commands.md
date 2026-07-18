# `specctl` Commands

Run commands from the repository root with Python 3.12:

```bash
python .omp/extensions/develop-from-spec/scripts/specctl.py <command>
```

When the extension is loaded, activation first shows the implementation-model selector from OMP's authenticated `models.yml` models, then a CR-agent selector with safe read-only choices (`reviewer`, `scout`, `librarian`). `/develop-from-spec-model` and `/develop-from-spec-cr-agent` reopen the corresponding selectors. The implementation type defaults to `task` and the CR type defaults to `reviewer`; override them with `--agent <implementation-agent>` / `--cr-agent <cr-agent>` or `--dfs-agent <implementation-agent>` / `--dfs-cr-agent <cr-agent>`. `/develop-from-spec new <change-id> --title "<title>" --agent task --cr-agent reviewer` creates the Change and starts the gated prompt. `/develop-from-spec resume <change-id> --agent task --cr-agent reviewer` resumes it. `/specctl <command> [args...]` runs any controller command without starting a prompt. Use `--dfs-model <provider/model>` to bypass the model selector; `--agent self` keeps implementation in the current session, but CR remains separate.

## Environment And Docs

- `check`: Validate documentation plus every active or archived Change artifact.
- `doctor`: Validate Python, extension installation, Wiki indexes, and CodeGraph.
- `docs build`: Parse Wiki TOML frontmatter and headings and deterministically generate root and sharded indexes.
- `docs check`: Verify parents, relations, generated output, and orphan shards without changing files.
- `docs describe`: Print the root summary and direct document branches.
- `docs tree [node-id]`: Print a semantic tree and follow index shard references.
- `docs read <node-id>`: Read the exact indexed Markdown line range.

## CodeGraph

- `graph ensure`: Check availability and freshness, sync, compare supported worktree files, and rebuild on mismatch.
- `graph explore <query...> [--max-files N]`: Select relevant code and call paths.
- `graph node <name> [--file path] [--offset N] [--limit N]`: Inspect a selected symbol or file.
- `graph impact <symbol> [--depth N]`: Find downstream consumers.
- `graph affected <files...> [--depth N]`: Find regression tests for changed source.

Each query runs `graph ensure`. A missing command, failed sync, failed rebuild, or remaining file mismatch returns nonzero and stops discovery.

## Change Lifecycle

- `change new <id> --title <title> --developer <name> --agent <implementation-agent> --cr-agent <cr-agent> [--compact]`
- `change status <id> --developer <name>`
- `change status <id> --developer <name> --stage <stage>`
- `change resume <id> --developer <name>`
- `change close <id> --developer <name> [--year YYYY]`

Stages must advance one at a time:

```text
discover -> scope -> plan -> execute -> verify -> document -> close
```

## Scope, Plan, And Evidence

- `scope view <id>`: Render the current scope as a chat-friendly Mermaid diagram and Markdown tables; it does not require either confirmation and is safe during the conversation.
- `scope confirm-chain <id>`: Validate an ordered chain with no orphan nodes and record the user's chain confirmation after the conversational review.
- `scope confirm-boundaries <id>`: Require chain confirmation and valid material boundary references, then record the user's boundary confirmation after the sequential decision review.
- `scope check <id>`: Require both confirmations, valid boundary references, and no unresolved question.
- `plan check <id>`: Validate task shards, DAG, references, and complete trace chains.
- `plan split <id> <source.json>`: Split a `{ "tasks": [...] }` plan into semantic task files.
- `plan context <id> <task-id> [--output path]`: Produce the minimal task, requirement, scope, and trace package.
- `evidence record <id> --task ... --test ... --phase ... --result ... --command ... [--artifact ...]`
- `evidence check <id>`: Require ordered red, unit, flow, regression, and verified evidence for every planned test.

## Independent CR Gate

CR is not performed by the implementation agent and is not a `specctl` confirmation shortcut. After each implementation task, the main session starts a separate OMP task with `agent: "reviewer"`; the reviewer is read-only and returns `APPROVE` or `CHANGES_REQUESTED` with coverage and severity-tagged findings. Pass `requirements.md`, `specctl scope view <id>`, confirmed boundaries/exclusions, Plan/task context, diff, tests, and evidence to the reviewer. The CR scope explicitly covers requirements/traceability, boundaries/exclusions, functionality, correctness/invariants, tests/evidence, regression/compatibility, security, concurrency/recovery, and observability/documentation. Repairs go back to the implementation role, followed by a fresh reviewer pass before `verify`. See [code-review.md](code-review.md) for the review matrix and output contract.

## Wiki And Adapters

- `wiki diff <id>`: Compare the Wiki with the change-start snapshot and write `wiki-diff.md` plus `wiki.patch`.
- `wiki verify <id>`: Verify Wiki indexes, Diff, and patch.
- `adapter generate --platform claude|cursor --output <path>`: Render a testable adapter from the bundled template.

Use global `--root <path>` before the command when operating outside the current repository root.
