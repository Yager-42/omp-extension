# Scope And Boundary Analysis

## Complete Flow

Describe the complete path required by the request: the initiating trigger, the behavior and state it changes, and every relevant consumer or observable result. The path may contain any meaningful concepts the agent discovers. Do not force an `input -> process -> output` taxonomy or require artificial node kinds. Give each persisted point a `NODE-...` ID and put ordered IDs in one or more `FLOW-...` sequences. Do not write “probably,” fallback field access, or speculative branches as facts.

## Conversational Chain Gate

Keep scope interactive. Present one proposed chain in plain language with the repository facts, alternatives, and explicit exclusions that support it. Ask exactly one question in a turn, with a recommendation and concrete impact; wait for the answer before asking the next question. Never ask the user to inspect or edit `scope.json`, and never batch unresolved flow questions. When the chain is settled, run `specctl scope view <change-id>` and show its Mermaid diagram and ordered-node table in the conversation. Ask one direct confirmation question, then run `specctl scope confirm-chain <change-id>` only after an affirmative response. Do not begin boundary analysis before this gate passes.

## Boundary Discovery

Walk the confirmed chain node by node and across each meaningful edge. Use these categories as an internal prompt when relevant, not as required rows:

- `invalid_input`: Required, empty, extra, malformed, oversized, and hostile inputs.
- `idempotency`: Duplicate create, resume, retry, delete, replay, and consumer deduplication.
- `ordering`: Event sequence, cursor semantics, stale reads, and out-of-order consumers.
- `concurrency`: Simultaneous requests, writers, cancellation, shutdown, and shared state.
- `retry`: Retry owner, backoff, replay point, caps, and permanent failures.
- `partial_failure`: State after one stage, provider, storage write, projection, or client operation fails.
- `cancellation_recovery`: Abort, disconnect, process restart, resume, terminal drain, and cleanup.
- `security`: Trust boundary, secrets, injection, authorization, data exposure, and proxy headers.
- `compatibility`: Schema evolution, old transcripts, old clients, deployments, and version ownership.
- `observability`: Stable events, diagnostics, health, evidence, correlation IDs, and actionable errors.

Classify each issue before involving the user:

- Engineering check: validate automatically through implementation and tests.
- Project default: inherit the behavior established by Wiki, code, tests, or conventions.
- Local reversible choice: choose the safest coherent implementation and keep it out of durable scope unless it constrains another task.
- Material decision: record a `BOUND-...` item because it changes business semantics, public contracts, scope, data models, security, or irreversible behavior.

Do not generate `not_applicable` rows and do not create a node/category Cartesian product. `boundary_coverage` is an optional compatibility field for older Changes, not a completeness gate. A Change may legitimately have an empty `boundaries` list.

## Boundary Confirmation Gate

After chain confirmation, inspect boundaries in chain order. When a material choice is found, present its context, affected nodes or edges, options, recommendation, and impact; ask only that one question and wait for the answer before inspecting or presenting the next. Persist and resolve the answer immediately. Do not show a batch of boundary questions.

When all material questions are resolved, run `specctl scope view <change-id>` and show the final Mermaid diagram/table, recorded decisions, and explicit exclusions. If there are no material decisions, say so directly. Ask one final confirmation question, then run `specctl scope confirm-boundaries <change-id>` only after an affirmative response. Do not enter Plan before both confirmation booleans are true.

When Flow or Node content changes, set both confirmations to `false`. When a material Boundary changes, set boundary confirmation to `false`.

## Grilling Gate

Use code, tests, Wiki, CodeGraph, and safe reversible defaults to answer questions first. Ask the user only when all conditions are true:

1. Multiple reasonable choices remain.
2. The choices produce different externally visible behavior or long-term constraints.
3. Existing facts and project conventions do not select one.
4. A safe reversible default cannot avoid the decision.

Then:

1. Put it in `open_questions` with a stable `Q-...` ID.
2. Ask only that one question.
3. Give a recommended answer and explain its concrete impact.
4. Record the user's answer as a decision.
5. Mark the question `resolved`.

Do not ask the user about naming, file placement, test mechanics, ordinary error handling, logging, retries, or similar engineering details when the repository already determines them. Do not manufacture an answer merely to pass `scope check`. Do not proceed to Plan while a blocking material choice remains unresolved.

## Compact Changes

Allow compact treatment only when all statements are true:

- One module owns the behavior.
- No public API or persisted shape changes.
- No new concurrency, retry, cancellation, or security behavior exists.
- No architecture boundary changes.
- Focused tests fully observe the behavior.

Still identify the input, output, invalid-input decision, test, code, evidence, and Wiki impact.
Compact changes still confirm the chain before confirming boundary analysis.
