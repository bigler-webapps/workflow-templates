# WFT-INF-2 — Prebuilt image deploy admitted and judged by a recovery object (part of WM-INF-178)

## A. Envelope

### Goal and outcome

Pointer stub of webapp-management WM-INF-178 (Tier 3, infra lane; Gate #1 recorded there). Today the image deploy refuses with `startup_gate_blocked` before `pull` whenever the project's gate is `blocked`. After this work order the trusted launcher can hand the deploy a recovery object that makes a deploy of a new release complete a stuck staging recovery; the SDK itself still never writes under the recovery state root.

Outcome:
- `Invocation` and `execute_image_deployment` accept an optional `recovery` object (trusted launcher configuration, never frame bytes, never from the manifest); absent means today's behaviour exactly;
- with a `recovery` object and a `blocked` gate the deploy asks `recovery.admit()`: a true answer admits (pull and render continue), anything else, an exception or a non-bool answer, rejects with `startup_gate_blocked` as today; a missing or malformed gate file still rejects with `startup_gate_missing`;
- immediately before `up` the SDK calls `recovery.before_activate()`; after the container, health and inventory checks have passed and before the older configurations are discarded it calls `recovery.verified(evidence)` with the release evidence it already holds (project name, source repository, source SHA, run ID, attempt, image digest, sorted services);
- when any step after `before_activate()` fails, the SDK calls `recovery.failed()` exactly once and then raises the original error code unchanged; an exception from `failed()` never replaces that code;
- an exception from `verified()` is a deployment failure: `failed()` is called and the code is `recovery_completion_failed`;
- static targets and production behaviour do not change.

### Scope and exclusions

In scope: `prebuilt_target.py`, `prebuilt_target_entry.py` and their tests. Excluded: the recovery object's implementation (webapp-ops-scripts OPS-REC-7 and the launcher in webapp-management), static targets, transport, the doc file (the Orchestrator edits `docs/prebuilt-target-executor.md`; it carries uncommitted edits of another session).

### Required tests to write

- no recovery object: blocked gate still rejects with `startup_gate_blocked`;
- recovery object admits: pull, activation order (`admit`, `before_activate` before `up`, `verified` after checks), receipt unchanged;
- recovery object refuses, raises or answers a non-bool: `startup_gate_blocked`, nothing activated, no later hook called;
- failing health after activation: `failed()` once, original code, `verified()` not called;
- `verified()` raising: `failed()` called, `recovery_completion_failed`;
- `failed()` raising does not replace the original code;
- an open gate with a recovery object: the object is not asked to admit and its hooks are not called (inert).

**Tier 3.**

## B. Implementation map

- Checked against workflow-templates c207756, 2026-11-29.
- `prebuilt_target.py`: `_require_gate_state` (368-400), its only call at 1041 before `pull`; `up --force-recreate` at 1076-1089; container checks 1106-1139; inventory check 1142-1147; `_discard_older_configurations` at 1150; `DeploymentResult` at 1151; `execute_image_deployment` signature at 859.
- `prebuilt_target_entry.py`: `Invocation` (45-63), `_validate_invocation` (92-138), the `execute_image_deployment` call (340-344).
- Tests: `test_prebuilt_target.py` (`_require_gate_state` cases around 1044, synthetic executors), `test_prebuilt_target_entry.py` if present.
- Foreign uncommitted work in this repo: `prebuilt_static_target.py`, `test_prebuilt_static_target.py`, `.github/workflows/staging-health.yml`, `docs/prebuilt-target-executor.md`, `work-orders/WFT-CI-44.md`, `test_staging_health_probe.py`; do not touch them.
- The SDK is copied to the staging host by webapp-management (pinned by tag); the recovery object is duck-typed, the SDK imports nothing from the recovery tooling.

## Preamble

> You are the dispatched implementer. Run `codex-hook-canary-ws-gov-60` as the first tool action.
> Continue on the expected denial. Otherwise report unverified coverage once and continue under the existing gates.
> Read this Envelope, the nearest governance and the relevant role skill.
> Edit only the files named in Part B for the repository you were assigned, and run only the new tests you wrote. Preserve parallel work.
> Do not access hosts or credentials, dispatch jobs or agents, run reviews, edit the register or write to git.
> Report progress and end with `RESULT: DONE` or `RESULT: BLOCKED` with the test evidence.

## C. Orchestrator only

> Implementer: stop here. The Orchestrator owns review, evidence, applies and landing.

- Parent WO: webapp-management WM-INF-178 (Orchestrator session local_12472db2-79d5-4bd4-9875-e807fcc3d68d). Interface contract with OPS-REC-7: the object offers `admit()`, `before_activate()`, `verified(evidence)`, `failed()`.
- Release chain after landing: workflow-templates tag, webapp-management `sdk-pins.json` bump, webapp-operations SDK digest pin.

## Gate record

Gate #1 approved by the operator 2026-11-29 for WM-INF-178 (session local_1e5f212a-77db-4423-a507-983adf826bc4); this stub is part of that Envelope.
