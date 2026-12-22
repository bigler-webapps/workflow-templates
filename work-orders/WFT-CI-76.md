# WFT-CI-76 — a failed image push in the release build names its kind of failure

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: when a release build fails while pushing an image, the log line says what kind of failure it was, so that a rerun, a token fix or a wait can be chosen without guessing.
- Expected outcome:
  1. A failed `docker push` ends with a fixed class in the existing failure line: refused by the registry (authentication or permission), network or timeout, registry error (5xx), rate limit, or, when none matches, the exit code as today. This holds for the main image and for additional images.
  2. The push output itself never reaches the log, the release manifest or an artifact.
  3. The other stages, the success path and the manifest are unchanged.
  4. Release v2.23.0 of workflow-templates contains the change, so that the weekly dependency round of 2026-12-22 can move every app's `publish-backend-image` pin to it.
- Background: hram's first Release Build on main (run 46999526168, 2026-12-03) failed with `stage=docker_push detail=exit_1`; the cause stayed unknown and the rerun was green.
- Existing capabilities: fixed stages and details in `release_build.py`; `_run` already bounds duration and captured output.

## Scope + non-goals
- In scope: the push stage of `release_build.py`, its tests, the changelog entry and the release v2.23.0.
- Non-goals: automatic retries, classes for other stages, the pin changes in the apps (weekly round), WFT-CI-75.
- Absorbs: WM-INF-206 (webapp-management).
- Carried: none

## Tier · precondition / gate
- Tier: 3 (release and publish job of every app). Effort: 2/10.
- Precondition: none.

## Risks
- The push runs with a registry credential: its output is read only in memory, with a size limit, and only a value of the fixed set leaves the function.
- Reading the output must not block or slow the push; a failure while reading falls back to today's exit code.
- The classes depend on Docker's wording; an unknown text falls back to the exit code and never to a wrong class.

## Required evidence
- T1: tests prove each class with realistic Docker and GHCR messages, the fallback for unknown text, the size limit, both image kinds and that a secret-shaped marker in the push output appears in no error, output or file.
- L1: the tag v2.23.0 exists on the landed commit and the changelog names it. Agent-run on the landing day. The first app build with the new pin belongs to the weekly round.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `.github/scripts/release_build.py:30-34` (fixed stages, details, exit pattern), `:36` (`ReleaseBuildError` validation), `_run` (child output handling), `:296` and `:309` (the two push calls), `main` (failure line).
- `.github/actions/publish-backend-image/action.yml:101` calls the script.
- Tests: `.github/scripts/test_release_build_action.py:543` (stage and detail cases), `:606` (allowed values), `:654` (command stubs).
- `CHANGELOG.md` (section `[Unreleased]`, and the line that names the current stable tag).
- Environment: Python 3 standard library only; the script runs on the project's own runner with the Docker CLI against `ghcr.io`.
- Two uncommitted files of another session are in the tree (`.github/scripts/prebuilt_static_target.py` and its test): do not touch them.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo WFT-CI-76 --repo workflow-templates`. The weekly round waits for the tag, so this WO runs first and in its own session.

## Review routing

Tier 3: general lenses (requirements, engineering, tests) and `sec_review`, concurrently, before the commit.

## Verification

`tests.py --wo WFT-CI-76 --select` once after the last fix; acceptance T1 via `acceptance.py`. The push to `main` and the tag push need SLOT/GO from the Infra Expertenchat, never 01:00-03:40 UTC.

## Release

After the landing: changelog section 2.23.0 with everything under `[Unreleased]`, commit, tag `v2.23.0` on that commit, push the tag. Then report the tag and its full commit SHA to the Infra Expertenchat, which completes the item in `work-orders/weekly-round-notes.md`.

## Register + commit

Register row via `wo.py`; WM-INF-206 in webapp-management is set `done` with a pointer to this WO when it is done.

## Gate record

Gate #1 approved by the operator 2026-12-22 (Infra Expertenchat local_352c82ad, answer "Freigeben, starten" to the question whether B3b is approved and two Orchestrator sessions start). The approval covers the release v2.23.0 (changelog, tag and tag push) once tests and review are green. Operator decision 2026-12-22 (same chat): the pin change of the apps goes into the weekly round of the same day.

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| WFT-CI-76-T1 | T | pass | 2026-12-22 16:17 | .claude/scratch/acceptance-WFT-CI-76 @23a7f30+40fe2783; scope release-actions, 36 tests; wall time includes runner startup; execution timing unavailable |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: MISSING: tests gate file (looked at .claude/scratch/test-gate/workflow-templates/WFT-CI-76/*.json)
- Acceptance: 1 pass, 0 fail, 0 unclear (source: workflow-templates/work-orders/WFT-CI-76.md, acceptance block)
- Review: claude/haiku, claude/sonnet · lenses: requirements, engineering, tests, sec_review · 19 raised · 5 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-WFT-CI-76-r1/collected.json, .claude/scratch/review-WFT-CI-76-r2/collected.json)
- Findings not accepted: 4e95992c none-for-rejected by_design; a8ff1309 none-for-rejected already_handled; 63fbe4bf none-for-rejected already_handled; 2fd16841 none-for-rejected by_design; 355d743b none-for-rejected incorrect; 8f0d1d26 none-for-rejected by_design; 6c0e691a none-for-rejected by_design; ea4be707 none-for-rejected by_design; c2e93051 none-for-rejected incorrect; 72dcbe2b none-for-rejected by_design; 4e94dcce none-for-rejected other; 888fd22a none-for-rejected by_design; a3796cc6 none-for-rejected by_design; fed2841c none-for-rejected incorrect. Reasons: the contract doc line follows from the new detail values; the release heading and WM-INF-206 are post-landing steps; `close()` is only reached when the reader thread has ended; the rest keeps behaviour the brief asked for.
- Carried: opened 42b08f95, 4b817cad, cc7c215d; resolved none (source: workflow-templates/work-orders/carried.md)
- Runtime/model: claude/haiku, claude/sonnet
- Part B: errors: `docs/release-deployment-contract.md` (diagnostics vocabulary) missing from the map, found by the Orchestrator
- Lessons learned: a `runner: wsl` scope records no per-test gate file, so the close-out reports the tests record as missing; the test evidence is the line below this block.
<!-- closeout:end -->

- Tests: `tests.py --wo WFT-CI-76 --scope release-actions --select` on `test_release_build_action.py` and `test_release_build_multi_image.py`: 45 passed, 0 failed (after the last fix).
- Implementation and fix pass: claude/sonnet. Review fixes after round 1: the push drain survives repeated read failures; three test cases added (not all parsed into the ledger counts above, the round 1 tests lens numbered its findings in a form the parser skips).
- Built beyond the Envelope list: the `detail` values in `docs/release-deployment-contract.md`.
- L1 pass 2026-12-22: annotated tag `v2.23.0` on `30b6c23264db471397d44d4f67fde5a7cff1ce11` (on `origin/main`); its `CHANGELOG.md` has the section `[2.23.0]` and names v2.23.0 as the current stable tag. The first app build with the new pin belongs to the weekly round.