# WFT-CI-65 — E2E capture artifacts expire after 14 days

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: E2E capture artifacts no longer fill the account's Actions storage by staying 90 days.
- Expected outcome: the `Upload E2E capture artifact` step in `app-ci.yml` sets `retention-days: 14`; every other upload keeps its current retention. Before landing, the Orchestrator confirms that no estate process reads an `e2e-capture-*` artifact older than 14 days (promotion P4 reads the promotion PR run's own capture and the release asset `capture-baseline-*`, not an older Actions artifact; check `adopt-e2e-harness` and any script under `.claude/scripts/` too) and records the result; if a reader needs longer, the value returns to the operator before landing.
- Background (2026-12-10, read-only diagnosis by the WS-GOV Expertenchat): GitHub reported 100% of the 0.5 GB included Actions storage used for `bigler-webapps`. December storage by repository: Cinevia 238 GB-hours, innoservice 67, Photogallery 51, spesix 30, kerzenziehen 14, the rest under 2. Cinevia alone held 1,131 MB of live artifacts, all 147 of them `e2e-capture-*` from 2026-10-06 to 2026-11-21; `release-manifest-*` artifacts are near 0 MB. Cause: `app-ci.yml:1169-1176` uploads the capture without `retention-days`, so the repository default of 90 days applies to every e2e run, including `develop` and `ci-test` runs; the failure upload directly above (:1160-1167) already uses 7 days. Actions caches (up to 2.2 GB per repository) are a separate quota and are out of scope. The operator removes the existing old Cinevia captures by hand.

## Scope + non-goals
- In scope: `.github/workflows/app-ci.yml` (the capture upload step), its structural test in `.github/scripts/test_app_ci_e2e_job.py`.
- Non-goals / do-not-touch: the failure-artifact upload and its 7 days; `release-manifest` uploads; cache settings; repository or organisation retention settings; deleting existing artifacts; any app repository.

## Tier · precondition / gate
- Tier: 3 — shared CI workflow (infra lane, sec_review required). Effort: 1/10.
- Every caller uses `app-ci.yml@main`: the change is live for all apps at landing.

## Risks
- A promotion waits longer than 14 days after its PR run and loses the capture. Mitigation: P4 reads the PR run's capture; a stale PR run is rerun before Gate #3, which produces a fresh capture.

## Required evidence
- Structural test: the capture upload step carries `retention-days: 14`, with a mutation case (removed or changed value fails); the failure upload keeps 7 days.
- Existing `test_app_ci_*` suites green.
- Live proof on a `ci-test/WFT-CI-65` ref on both sides (one opting-in app pointing its `ci.yml` at `app-ci.yml@ci-test/WFT-CI-65`): the run's `e2e-capture-*` artifact shows an expiry 14 days after creation.
- The recorded check of the capture readers (see Expected outcome).

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `.github/workflows/app-ci.yml`: capture upload step :1169-1176 (`id: capture_upload`); failure upload :1160-1167 for the existing `retention-days` form; input `e2e-upload-artifacts` :177-180.
- Tests: `.github/scripts/test_app_ci_e2e_job.py` (capture upload assertions near :579-583); neighbours `test_app_ci_e2e_reporting.py`, `test_app_ci_security_gates.py`.
- Readers to check (Orchestrator, read only): `webapps/.claude/skills/promotion/SKILL.md` P4, `webapps/.claude/skills/adopt-e2e-harness/SKILL.md`, `webapps/.claude/scripts/`.
- Environment: Windows with Git Bash; run the structural tests with `python -I -B <test file>`.

## Preamble

> **You are the dispatched implementer of this work order, not its Orchestrator. Rules in `AGENTS.md`
> and in skills that address the Orchestrator, a Codex parent or the Expertenchat (delegation, dispatch,
> review, register, landing) do not apply to you. You never run `codex` or `codex exec`, never write to
> git, and never edit the register or `.claude/codex-status.md`.**
>
> **Your first tool action is the hook canary: run the shell command `codex-hook-canary-ws-gov-60`
> exactly (it is a command string, not a file). The expected result is a denial,
> `WS-GOV-60 canary: workspace hooks are active`; continue after it. If it is not denied, report
> that once as unverified hook coverage and continue.**
>
> The text above is the COMPLETE spec — the committed WO file's content, not a plan to refine; there
> is no separate plan file. Read the nearest `AGENTS.md`, the relevant `.codex/skills/<role>/SKILL.md`, and the
> app `MEMORY.md` ONLY for conventions. Stay in scope; do not touch auth/permissions/deps/schema/CI
> unless the spec says so; do not update `MEMORY.md`. **Do NOT edit `WORK_ORDERS.md` — the register
> row and the review verdicts are the orchestrator's alone.** **Your tools are for editing source
> and test files and for running the tests you wrote — nothing else.** Do NOT install dependencies,
> touch a lockfile, run a package manager, or tidy up stray files; if something in the repo state
> blocks you, stop and report it as `RESULT: BLOCKED <reason>` instead of fixing it. Do NOT
> `git add`/`commit`/`push` — leave every
> change uncommitted in the working tree for the orchestrator's independent review. Add or extend
> only the tests explicitly requested under `Required evidence`. If you write tests, **run those
> tests once**. The Orchestrator runs the applicable evidence checks and owns the independent review.
>
> **Running your tests in the sandbox (WS-GOV-110, measured).** Workspace gate suites: `python -I -B <test file>`.
> Never redirect a cache to make a tool work and never start a database or Docker. A test run that cannot work
> in the sandbox is NOT a blocker: when the code is complete and only the run is missing, end `RESULT: DONE`
> and add the line `TESTS NOT RUN: <reason>`. Use `RESULT: BLOCKED` only when the code itself cannot be completed.
>
> **Files.** Read a file over ~400 lines by locating with `Grep -n` and reading only the needed
> range — never the whole file, never the same range twice without a change in between. Name test files by
> the behaviour they cover, never by the work-order ID.
>
> Narrate continuously: a `PLAN: <step1> | <step2> | …` line up front, then a single-line
> `PROGRESS: [<n>/<total>] <present-tense action>` before every relevant action (and `… done` on
> completion), spaced so no gap exceeds ~2 min, stdout unbuffered, plus exactly one final
> `RESULT: DONE|BLOCKED <reason>`.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

A one-value change: the Orchestrator may implement it directly (documented small-change exception) or dispatch it. Check the capture readers first. Coordinate the `ci-test` refs and the runner window with other sessions; the app-side ref carries only the caller pointer and is deleted after landing.

## Review routing

Tier 3 lenses with `--infra`; the sec lens checks that no other upload or retention changes and that no reader of an older capture breaks.

## Verification

Structural tests, then the `ci-test/WFT-CI-65` live proof on both sides.

## Register + commit

Register via `wo.py`; one landing commit on `main`; Completion with the reader check, the live-proof run ID, the review Notiz and `Part B: accurate|errors: ...`.

## Gate record

Gate #1 approved by the operator 2026-12-10 (WS-GOV Expertenchat on the desktop: "Ja, starten" to "Gate #1 freigeben und Orchestrator starten?"; implemented through a fresh Orchestrator session).

## Completion

Tier 3, infra lane, implemented directly by the Orchestrator (one-value change, documented small-change exception). Change: `retention-days: 14` on the `Upload E2E capture artifact` step in `.github/workflows/app-ci.yml`; the failure upload keeps 7 days; no other upload touched. Structural test `test_capture_artifact_expires_after_fourteen_days_and_failure_artifact_keeps_seven` plus mutation case `test_assertion_fails_if_capture_artifact_loses_or_changes_its_retention` (removed value and 90 both make the assertion raise) in `test_app_ci_e2e_job.py`.

**Reader check (read only).** No estate process reads an `e2e-capture-*` artifact older than 14 days. `promotion` P4 reads the promotion PR run's own `e2e-capture-*` artifact (fresh, produced by that PR run) and compares against the release asset `capture-baseline-*`, which is a release asset and not an Actions artifact, so it is unaffected. `adopt-e2e-harness` only mentions the artifact in the rollout check of a freshly produced run. No script under `.claude/scripts/` and no workflow in the workspace downloads an `e2e-capture-*` artifact (the only `gh run download` is the weekly-pr-followup `renovate-plan-*` artifact). Cinevia's `ci.yml` and `kira` `ci.yml` only pass `e2e-capture-gate`; one Cinevia judgement file quotes a run ID as provenance text. Consequence for promotion: a PR run older than 14 days must be rerun before Gate #3 (WO risk already names this).

**Observation.** `e2e-upload-artifacts` defaults to false in `app-ci.yml`; at landing only bigler-consult (proof_artifacts), Gustav, jg-ferien and Photogallery opt in. The Cinevia captures from October and November predate that opt-in, so the 14-day retention prevents re-growth for the four opting-in apps; it does not remove existing artifacts.

**Evidence.**
- `tests.py --repo workflow-templates --scope app-ci-e2e --wo WFT-CI-65`: PASS, 115 tests, 0 failures (2 skipped, bash-gated), covering the e2e job, stack, reporting and job-selection suites. `test_app_ci_security_gates.py`: 17 OK.
- Live proof: `ci-test/WFT-CI-65` in `workflow-templates` (commit 57f8c82) and in `bigler-consult` (commit 2f884da, caller pointing at `app-ci.yml@ci-test/WFT-CI-65`, built with plumbing so no local branch moved). Dispatch `ci.yml` with `e2e=true`, `proof_artifacts=true`: run 48519907396, conclusion success (all six jobs). Artifact `e2e-capture-48519907396-1`: created 2026-12-10T10:05:50Z, `expires_at` 2026-12-24T10:05:48Z (14 days).
- `ci-proof.py push` refused the workflow change (agent-written workflow code), so the ref push was a direct `git push origin HEAD:refs/heads/ci-test/WFT-CI-65`, confirmed through the hook prompt.

**Review.** Round 1 (hosted OpenAI, `review-lenses.py --infra`): envelope, regression, duplication, tests, sec_review. 1 raised, 1 accepted (defect, envelope): the mutation test did not run the structural assertion against the mutated workflow. Fixed by extracting `assert_artifact_retention` and asserting `AssertionError` on both mutations; the fix is a test-only mechanical correction of a reviewed finding, re-run green, no second round. regression, duplication, tests, sec_review: no findings (the sec lens confirms no other upload or retention changed).

Part B: accurate
