# WFT-CI-63 — Kuma sync forwards json-query fields (pointer to WM-INF-184)

## A. Envelope

Pointer stub. Scope, exclusions, tests and Gate #1 are in `webapp-management/work-orders/WM-INF-184.md` (scope extension of 2026-11-30, "Sync support"). The Kuma sync forwards `jsonPath`, `jsonPathOperator` and `expectedValue` for `json-query` monitors, so the prepared WM-INF-183 monitors sync as declared. A json-query declaration without all three is rejected. Existing monitor types produce the same client calls as before. Implementation only.

Addendum 2026-11-30 (reopened, approved by the Infra Expertenchat inside the WM-INF-184 scope extension): the pinned client `uptime-kuma-api-v2` (1.0.2, and 1.0.3) has no `jsonPathOperator` parameter in `add_monitor`; the live run failed with `_build_monitor_data() got an unexpected keyword argument 'jsonPathOperator'`. `edit_monitor` merges its kwargs into the existing monitor dict and already works. Fix, local to `scripts/kuma_sync.py`, no client version change: when a json-query monitor is created, call `add_monitor` WITHOUT `jsonPathOperator`, read `monitorID` from the response, then call `edit_monitor(monitorID, jsonPathOperator=<declared>)` through the same retrying session call. A missing `monitorID` in the response is an error naming the monitor. The edit path and all other monitor types are byte-identical to before. Both add call sites (single and `multi`) use one shared helper. Tests use a fake client whose `add_monitor` rejects `jsonPathOperator` like the real client and returns `{"monitorID": n}`, and assert the operator reaches Kuma on both the add and the edit route.

Tier 3 (monitoring of production infrastructure, shared workflow script).

## B. Implementation map

- `scripts/kuma_sync.py`: add call sites ~1011 (`sync_monitors`) and ~1162 (`sync_monitors_multi`); kwargs built in `_build_monitor_kwargs` ~548-612.
- `scripts/tests/test_kuma_sync.py`: fakes `FakeApi` ~174, `RecordingApi` ~785 (its `add_monitor` returns None), json tests ~806-891.
- Client behaviour (installed `uptime_kuma_api`): `add_monitor(**kwargs)` builds the payload with `_build_monitor_data`, which has `jsonPath` and `expectedValue` but no `jsonPathOperator`; it returns the server response including `monitorID`; `edit_monitor(id_, **kwargs)` updates the fetched monitor dict with kwargs and sends it.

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
