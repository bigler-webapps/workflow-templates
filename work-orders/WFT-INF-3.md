# WFT-INF-3 — SDK recreate path at the deployed release (workflow-templates part of WM-INF-217)

## A. Envelope

Pointer stub. The authoritative Envelope is `webapp-management/work-orders/WM-INF-217.md`, Part A (Goal and outcome, Scope, Risks, Required tests). This work order carries only the part that lands in `workflow-templates`:

- In scope: the SDK recreate mode of `prebuilt_target.py` (a second entry beside `execute_image_deployment`) and its tests and doc.
- Outcome of the mode: it recreates the long-running services of one target at images supplied by the trusted caller as an exact service-to-pinned-image map. It renders the compose configuration anew from the target's runtime environment as delivered at that moment, builds and pulls nothing other than those digests, never starts one-shot services, runs no migration, applies the same path, mount, control-file and ownership validation and the same health wait as a deploy, and reports fixed error codes. A missing, partial or mismatching image map is refused before anything is stopped.
- Not in scope: the deploy path (`execute_image_deployment`) must stay byte-for-byte unchanged in behaviour; its existing tests stay green without edits. No change to the manifest, transport or static modules.
- Tier 3, shared template. Lands on `main` of `workflow-templates` first; the launcher pin in `webapp-management` follows.

## B. Implementation map

- `.github/scripts/prebuilt_target.py`: `_validate_target` `:196`, `_private_inputs` `:381`, `_validate_rendered_mounts` `:417`, `_gated_configuration` `:530`, `_decode_ps` `:839`, `execute_image_deployment` `:978` (render `:1074-1152`, gate `:1163-1194`, `up` `:1201`, health `:1220-1273`).
- Tests: `.github/scripts/test_prebuilt_target.py` (existing executor fakes); new tests go into a new module named by behaviour.
- Doc: none for the implementer (the file carries a parallel session's uncommitted edit; the Orchestrator adds the recreate section).
- Existing capabilities: the recovery admission (`_require_gate_state`) and the configuration lock (`_lock_configurations`) already serialize a deploy; the recreate takes the same lock.
- Environment: pure Python, no Docker or host access in the sandbox; tests use the fake executor.

## Preamble

> You are the dispatched implementer. Run `codex-hook-canary-ws-gov-60` as the first tool action.
> Continue on the expected denial. Otherwise report unverified coverage once and continue under the existing gates.
> Read this Envelope, the nearest governance and the relevant role skill.
> Edit only the files named in Part B for the repository you were assigned, and run only the new tests you wrote. Preserve parallel work.
> Do not access hosts or credentials, dispatch jobs or agents, run reviews, edit the register or write to git.
> Report progress and end with `RESULT: DONE` or `RESULT: BLOCKED` with the test evidence.

## C. Orchestrator only

> Implementer: stop here. The Orchestrator owns review, evidence, applies and landing.

- Claude Orchestrator only. Infra lane, Tier 3, own review round. Child of WM-INF-217 (report back to the Orchestrator of that WO).
- CI proof through a `ci-test/WFT-INF-3` ref (AGENTS.md exception (b)).

## Gate record

Gate #1 approved by the operator 2026-12-03 under WM-INF-217 (click in session local_1e5f212a-77db-4423-a507-983adf826bc4); this stub carries the workflow-templates part.

## Completion

- Landed: `execute_image_recreate` in `.github/scripts/prebuilt_target.py` (deploy path untouched), tests in `.github/scripts/test_prebuilt_target_recreate.py` (16 tests), scope command in `project.yaml`. Scope `prebuilt-target`: 258 tests, 0 failures (local, `tests.py`).
- Review: codex/gpt-6.1-terra and gpt-6-luna, lenses envelope, regression, duplication, tests, sec_review, two rounds, sec_review no findings. Round 1: 8 raised, 2 accepted (one-shot config directories discarded though recovery reloads them via the one-shot labels: fixed; missing flag/identity tests: added). Round 2: 7 raised, 3 accepted (`--no-deps` skips the dependency wait: sidecars now `up --wait`; inventory and one-shot safeguard tests added). Worst accepted: defect.
- Declined or carried: unqualified `pull` also pulls the policy-pinned sidecar digests, as a deploy does (no other reference is pulled); a one-shot container at a differing image is caught by the post-`up` inspection, not before (the map comes from the launcher journal of a validated deploy, whose primary digest the launcher compares); image repositories per service are not cross-checked in the SDK; the lifecycle blocks are duplicated from `execute_image_deployment`, not refactored (duplication lens round 1, nit); the fake executor injects the runtime value into its model, so the runtime test pins the override and env-file wiring, not Compose resolution.
- Deviations: no `ci-test/WFT-INF-3` proof (SDK script only, no workflow file changed; the scoped suite is the evidence). The recreate section of `docs/prebuilt-target-executor.md` stays uncommitted in the working file because it also carries another session's HRAM cutover edits; the hunk is ready and lands with that owner's commit.
- Part B: accurate.
