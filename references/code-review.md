# Independent Code Review (CR)

## Role separation

The implementation agent and the CR agent are different task roles:

- `task` (or the explicitly selected implementation agent) writes code and tests for the planned task. It reports what it changed and what it ran, but it does not perform CR or issue an approval verdict.
- The selected CR agent (default `reviewer`) is a dedicated read-only task agent. On extension activation, choose from `reviewer`, `scout`, or `librarian`; reopen the picker with `/develop-from-spec-cr-agent`. Custom CR agents can be supplied with `--cr-agent <omp-agent>` or `--dfs-cr-agent <omp-agent>`. It inspects the implementation, tests, scope, and evidence; it must not edit files or silently repair findings.
- The main session owns orchestration, asks the implementation agent to repair findings, and starts a new pass of the selected CR agent after every repair that could affect the review.

Even with `--agent self`, implementation remains separate from CR: the current session may implement, but CR still runs through a task call with the selected CR agent.

## Inputs to review

Give the reviewer all of the following before asking for a verdict:

1. `requirements.md` and the acceptance statements.
2. The rendered scope from `specctl scope view <change-id>`, including the complete Flow, Nodes, exclusions, and confirmed material Boundaries.
3. The active task context, Plan, traceability links, and affected files/symbols.
4. The implementation diff and the implementation agent's test commands/results.
5. Existing conventions, affected tests, and any runtime evidence already recorded.

The reviewer must inspect the repository and source directly. Agent summaries are evidence pointers, not facts.

## Review coverage

Review each area and record `covered`, `not applicable` with a reason, or a finding:

| Area | Questions |
| --- | --- |
| Requirements and traceability | Does every relevant `REQ` and acceptance statement map to the changed code and tests? Are any requirements silently dropped or invented? |
| Scope and boundaries | Does the implementation follow the confirmed Flow and exclusions? Is every referenced `BOUND` decision honored at the affected Nodes/edges? Did the change introduce an unconfirmed material decision? |
| Functionality | Do normal, alternate, invalid, empty, duplicate, and terminal paths behave as required? Do public API, CLI, UI, persistence, and workflow consumers observe the intended contract? |
| Correctness and invariants | Are state transitions, ordering, identity, serialization, ownership, cleanup, and failure atomicity correct? Are errors surfaced rather than hidden by fallbacks? |
| Tests and evidence | Do tests fail for plausible regressions and cover acceptance, boundaries, errors, and integration flow? Do recorded commands/results match observed output? |
| Regression and compatibility | Are existing callers, persisted records, schemas, clients, providers, deployments, and resume/upgrade paths preserved or intentionally migrated? |
| Security | Are trust boundaries, authorization, secrets, injection, data exposure, validation, and public/private serialization handled correctly? |
| Concurrency and recovery | Where applicable, are retries, idempotency, races, cancellation, shutdown, partial failure, replay, and recovery behavior safe? |
| Observability and documentation | Are stable diagnostics/events/metrics and Wiki or contract updates consistent with the actual behavior? |

Do not waive an area merely because the diff is small. Mark it not applicable with a concrete reason.

## Required output

The reviewer must return:

```text
## CR verdict
APPROVE | CHANGES_REQUESTED

## Coverage
| Area | Status | Evidence |
| ... | covered/not applicable | file, symbol, test, or reason |

## Findings
- [Blocker|Major|Minor|Note] `path:line` — observed problem, violated requirement/boundary, concrete impact, and fix direction.

## Residual risk
- Remaining uncertainty or explicitly accepted Minor/Note items; write `None` when empty.
```

`APPROVE` requires no Blocker or Major findings, every applicable area covered, and every Minor finding either fixed or explicitly dispositioned. A missing section or unsupported assertion is not approval.

After every reviewer pass, the main session writes the latest verdict, coverage table, findings, repair dispositions, reviewer identity, and observed evidence to `docs/changes/active/<change-id>/review.md`. Replace the record after a re-review; keep raw reviewer transcripts in ignored workspace logs.

## Gate and repair loop

The workflow order is:

```text
implementation task -> independent reviewer -> repair task -> independent reviewer (if repaired) -> verify
```

The main session must not enter `verify`, `document`, or `close` while the CR verdict is `CHANGES_REQUESTED`, a required coverage area is missing, or a finding has no disposition. The implementation agent may repair code after CR, but it must not convert its own repair summary into a CR approval. A new diff invalidates the previous approval for the affected scope.
