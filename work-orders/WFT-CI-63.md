# WFT-CI-63 — Kuma sync forwards json-query fields (pointer to WM-INF-184)

## A. Envelope

Pointer stub. Scope, exclusions, tests and Gate #1 are in `webapp-management/work-orders/WM-INF-184.md` (scope extension of 2026-11-30, "Sync support"). The Kuma sync forwards `jsonPath`, `jsonPathOperator` and `expectedValue` for `json-query` monitors, so the prepared WM-INF-183 monitors sync as declared. A json-query declaration without all three is rejected. Existing monitor types produce the same client calls as before. Implementation only.

Tier 3 (monitoring of production infrastructure, shared workflow script).

## B. Implementation map

- `scripts/kuma_sync.py` (`_build_monitor_kwargs` ~548-612, `_monitor_changed` ~503-545) and `scripts/tests/test_kuma_sync.py`.

## Preamble

> You are the dispatched implementer. Run `codex-hook-canary-ws-gov-60` as the first tool action.
> Continue on the expected denial. Otherwise report unverified coverage once and continue under the existing gates.
> Read WM-INF-184 Part A and its Gate record, the nearest governance and the relevant role skill.
> Edit only the files named in Part B for this repository, and run only the new tests you wrote. Preserve parallel work.
> Do not access hosts or credentials, dispatch jobs or agents, run reviews, edit the register or write to git.
> Report progress and end with `RESULT: DONE` or `RESULT: BLOCKED` with the test evidence.

## C. Orchestrator only

> Implementer: stop here. The Orchestrator owns review, evidence and landing.

- Review and completion recorded here and in WM-INF-184.

## Gate record

Covered by WM-INF-184 Gate #1 and its scope extension, approved by the operator 2026-11-30.
