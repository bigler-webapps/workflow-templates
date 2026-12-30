# WFT-CI-70 — Shared CI without the dead licence key and the retired deploy path

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: the shared CI carries nothing any more that no app uses: the MUI licence key, the old deploy action, the old monitor registration and the retired Tailscale tag.
- Expected outcome:
  1. No file of `workflow-templates` names the MUI licence key, except the changelog and work orders. An app image is built with the same result as before.
  2. The actions `deploy-app` and `register-kuma-monitors` and the script `guarded_deploy.py` are gone, together with the tests that only cover them.
  3. `tailnet-connect` has no default tag. Every caller names its tag; `staging-health.yml` keeps `tag:ci-health`.
  4. The staging health check uses Playwright 1.66.1, the version of the apps.
  5. Every test file under `.github/scripts` that remains belongs to a test scope in `project.yaml`.
- Package: this order, `webapp-management` WM-INF-119 and `webapp-template` WT-SYNC-3 are one package ("CI-Aufräumpaket") for one Orchestrator session. This order lands first.
- Existing capabilities: release builds publish through `publish-backend-image`; deploys run on `ops`; monitors are written by the sync on the monitoring host. Nothing new is built.

## Scope + non-goals
- In scope: the five outcomes in `workflow-templates`, the README, the changelog and the documents that describe the removed parts, and one new version tag after the landing.
- Replaces / removes (approved with this order): `.github/actions/deploy-app/`, `.github/actions/register-kuma-monitors/`, `.github/scripts/guarded_deploy.py`, the input `vite_app_mui_license_key` of `publish-backend-image`, the secret `VITE_APP_MUI_LICENSE_KEY` of `app-ci.yml`, and the tests of these parts. Test cases in the same files that check a remaining part are kept, among them the cases on `publish-backend-image` and the cases that assert that retired actions stay away.
- Also covers WFT-CI-75 (Playwright in the staging health check). WFT-CI-33 (stricter check of caller inputs) and CI-14 (tests as a GitHub job) were closed by the operator on 2026-12-28 and are not part of this order.
- Non-goals / do-not-touch:
  - `scripts/kuma_sync.py`: `webapp-management` pins this file by checksum, so even a changed comment stops the monitor sync. Its texts that name `register-kuma-monitors` stay.
  - `terraform-plan`, `terraform-apply`, `publish-static-release`, `check-routine-cli`, `deploy_toolchain.py`, `private_origin_keys.py` and everything named `prebuilt_*`: in use or a question of its own.
  - The foreign uncommitted files `.github/scripts/prebuilt_static_target.py` and `.github/scripts/test_prebuilt_static_target.py`.
  - The ansible roles, the caller inputs of `app-ci.yml`, and the workflow files of the apps.
  - Row 848a7055 (WFT-CI-68) stays open for the text in `scripts/kuma_sync.py`.
- Carried: 658d036c (WFT-CI-68)

## Tier · precondition / gate
- Tier: 3 (release build and shared CI of every app; removes existing parts). Effort: 5/10.
- Precondition: none. The push needs SLOT/GO from the Infra Expertenchat, because `app-ci.yml@main` and `staging-health.yml@main` are live for every app with the push.

## Risks
- **Main risk: one mistake in `app-ci.yml` turns the CI of every app red.** Therefore the changed file runs once in a real app before the landing. Way back: revert the commit; no data is involved.
- `publish-backend-image` is pinned by commit in every app. An app receives the change only with its next pin. Some production branches still pass the removed input; GitHub reports an unknown input of an action as a warning and does not stop the job.
- `app-ci.yml` loses a declared secret. All callers use `secrets: inherit`, checked on 2026-12-28 for every app; a caller that names the secret explicitly would fail at the start of the workflow.
- An app whose Dockerfile still declares the build argument gets an empty value, as today, since the key itself was deleted with WM-SEC-47.
- `webapp-management-template` pins the old actions to old tags; it is not affected.

## Required evidence
- T1: the tests of the shared CI jobs pass, and show that the image builds receive no licence argument.
- T2: the tests of the release build pass with the two remaining build arguments (survey_app address and site).
- T3: the tests of the staging health check pass with Playwright 1.66.1 and the named tag.
- T4: the tests that so far had no scope run in their new scope, among them the kept cases on `publish-backend-image` and `tailnet-connect`.
- L1, before the landing: one CI run of one app against the changed `app-ci.yml` (test refs on both sides, procedure in `orchestrate-codex`) with backend, frontend, security and E2E jobs, green.
- L2, after the landing: one run of the staging health check of one app, green, and the next regular CI run of any app on `main` of the shared CI, green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- **Licence key:** `.github/workflows/app-ci.yml:199,304,316,469,475,600,753,766,771,910,914`; `.github/actions/publish-backend-image/action.yml:43,90,142,163`; `.github/scripts/release_build.py:340,349`.
- **Tests on the key:** `.github/scripts/test_app_ci_e2e_job.py:214`, `test_app_ci_image_build.py:58`, `test_app_ci_pip_audit_step.py:133,211,355`, `test_app_ci_security_gates.py:101`, `test_deploy_app_action.py:44`, `test_release_build_action.py:166,453,500-509`.
- **Retired deploy path:** `.github/actions/deploy-app/action.yml`, `.github/actions/register-kuma-monitors/action.yml`, `.github/scripts/guarded_deploy.py`.
- **Tests on the deploy path:** `test_deploy_connection_diagnostics.py`, `test_deploy_scalar_validation.py` (only `deploy-app`); `test_deploy_app_action.py` (cases with `DEPLOY_ACTION` and `PUBLISH_ACTION` mixed); `test_stack_recovery_callers.py` (`DeployCallerTests` uses the script, `ActionAdoptionTests` checks that retired actions stay away); `test_tailnet_job_args.py:20,28`; `test_tailnet_probe_guard.py:15-16`.
- **Tag:** `.github/actions/tailnet-connect/action.yml:6,26`; caller `.github/workflows/staging-health.yml:133-137`; samples in `test_tailnet_connect_probe.py`, `test_staging_health_probe.py:50`.
- **Playwright:** `.github/workflows/staging-health.yml:355-356`; `test_staging_health_auth_smoke.py:298,301`.
- **Documents:** `README.md:34,36`, `CHANGELOG.md`, `docs/release-deployment-contract.md:205,236`.
- **Test scopes:** `project.yaml` (scopes `app-ci-e2e`, `restic-floor`, `release-actions`, `staging-health`, `prebuilt-target`); test files that import bash steps need the runner `wsl`.
- **Environment constraints:** the working tree holds two uncommitted files of another session (named in Part A); they stay as they are.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Dispatch per `orchestrate-codex/references/phase-dispatch.md`. Package order: WFT-CI-70, then WM-INF-119, then WT-SYNC-3; each order lands on its own. The T4 scope is created by the implementer; add its row to the acceptance file once the scope exists and note it in Completion.

## Review routing

Tier 3: general lenses and the security lens. Ask the regression lens to list, for each removed file, every caller in the workspace (`git grep` on `main` and `develop` of every repository).

## Verification

T rows via `acceptance.py`. L1 through the test refs of exception (b) in `AGENTS.md`; the refs are deleted after the landing. Ask the Infra Expertenchat for SLOT/GO before the push to `main`. After L2 set the version tag that follows v2.23.0 and add no pin round: the apps take the new commit with their next regular pin.

## Register + commit

Rows via `wo.py`; `done` for WFT-CI-70 and WFT-CI-75 after L2. Resolve row 658d036c with the landing.
Report back to: local_352c82ad-06db-4503-bbca-a5a9c223d20c

## Gate record

Gate #1 approved by the operator 2026-12-28 (Infra Expertenchat local_352c82ad, answer "Freigeben, starten")

- Approved with it: the removals named in Part A and one new version tag after the landing.
- 2026-12-28: CI-14 and WFT-CI-33 are closed instead of built (operator, answer "Beide schliessen").
- Order of the approved orders: WM-INF-344, then the package WFT-CI-70 / WM-INF-119 / WT-SYNC-3, then WM-INF-343, then WM-GEO-10; one Orchestrator at a time in `webapp-management`.

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| WFT-CI-70-T1 | T | pass | 2026-12-30 07:48 | .claude/scratch/acceptance-WFT-CI-70 @16f546f+b7f32a59; scope app-ci-e2e, 141 tests; wall 27.40s; reported test time 25.84s; files/classes: .github.scripts.test_app_ci_e2e_job.WftCi30StructuralTests 0.06s, .github.scripts.test_app_ci_e2e_job.WftCi32StructuralTests 0.79s, .github.scripts.test_app_ci_e2e_job.WftCi35MailDirectoryTests 0.01s, .github.scripts.test_app_ci_e2e_job.WftCi36FailedMailCopyTests 0.01s, .github.scripts.test_app_ci_e2e_job.WftCi37CaptureGateTests 3.94s, .github.scripts.test_app_ci_e2e_job.WftCi38SpecFailureTests 7.43s, .github.scripts.test_app_ci_e2e_job.WftCi40GitMountTests 0.01s, .github.scripts.test_app_ci_e2e_job.WftCi41SpecSelectionTests 13.60s, .github.scripts.test_app_ci_e2e_job.WftCi49NetworkNamespaceTests 0.01s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 29.78s; reported test time 0.92s; files/classes: .github.scripts.test_app_ci_pip_audit_step.AuditedSetTest 0.32s, .github.scripts.test_app_ci_pip_audit_step.BrokenAuditToolTest 0.22s, .github.scripts.test_app_ci_pip_audit_step.RequiredGuaranteesTest 0.31s, .github.scripts.test_app_ci_pip_audit_step.SecretTest 0.07s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 32.42s; reported test time 1.43s; files/classes: .github.scripts.test_app_ci_security_gates.WftCi23BanditLiveMutationTest 1.41s, .github.scripts.test_app_ci_security_gates.WftCi23StructuralTests 0.03s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| WFT-CI-70-T2 | T | pass | 2026-12-30 07:48 | .claude/scratch/acceptance-WFT-CI-70 @16f546f+b7f32a59; scope release-actions, 49 tests; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable |  |
| WFT-CI-70-T3 | T | pass | 2026-12-30 07:48 | .claude/scratch/acceptance-WFT-CI-70 @16f546f+b7f32a59; scope staging-health, 30 tests; wall 7.06s; reported test time 5.39s; files/classes: .github.scripts.test_staging_health_auth_smoke.WftCi31StructuralTests 0.10s, .github.scripts.test_staging_health_probe.StagingHealthProbeTests 5.29s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| WFT-CI-70-T4 | T | pass | 2026-12-30 07:48 | .claude/scratch/acceptance-WFT-CI-70 @16f546f+b7f32a59; scope shared-ci-actions, 165 tests; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable; wall time includes runner startup; execution timing unavailable |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate app-ci-e2e: affected set GREEN listed 151 green 149 red 0 flaky-known 0 (source: .claude/scratch/test-gate/workflow-templates/WFT-CI-70/app-ci-e2e.json); gate staging-health: affected set GREEN listed 30 green 30 red 0 flaky-known 0 (source: .claude/scratch/test-gate/workflow-templates/WFT-CI-70/staging-health.json)
- Acceptance: 4 pass, 0 fail, 0 unclear (source: workflow-templates/work-orders/WFT-CI-70.md, acceptance block)
- Review: codex/gpt-6.2-sol, codex/gpt-6.3-astra, agy/gemini-helium-high · lenses: requirements, engineering, tests, sec_review · 14 raised · 8 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-WFT-CI-70-r1/collected.json, .claude/scratch/review-WFT-CI-70-r1-patch-delta/collected.json)
- Findings not accepted: ebcb4f64 blocker by_design; 4dd7f7ce defect by_design; 77ccc3c1 defect duplicate; 41970a15 defect by_design; 37edb269 unknown duplicate; 919ad70b unknown duplicate [Judgement: ebcb4f64 and 4dd7f7ce ask for L1 and T results, which the WO produces after the review fixes; 77ccc3c1 repeats c25220d2 (CHANGELOG stable tag); 41970a15: the MUI-key scan skips .env files on purpose, they are never read; 37edb269 and 919ad70b repeat accepted delta findings]
- Carried: opened 871df942; resolved 658d036c (source: workflow-templates/work-orders/carried.md)
- Runtime/model: codex/gpt-6.2-sol, codex/gpt-6.3-astra, agy/gemini-helium-high
- Part B: errors: outdated line numbers for `release_build.py` (386/396, not 340/349) and `docs/release-deployment-contract.md` (217/248, not 205/236), found by the Orchestrator
- Lessons learned: `required: true` on a composite-action input does not stop an empty value, so the step has to check it. A kept test of retired parts has to be extended to the newly retired ones. Before a declared secret leaves a reusable workflow, check how every caller passes secrets.
<!-- closeout:end -->

Orchestrator notes:

- L1 passed 2026-12-30: kerzenziehen run 52698111650 on `ci-test/WFT-CI-70` (both sides), jobs backend, frontend, security, image-build, validate-inputs and e2e green.
- T4 row added to the acceptance file once the scope `shared-ci-actions` existed.
- Carried 658d036c (WFT-CI-68): every remaining test file under `.github/scripts` is in a test scope now; the files that only covered removed parts are deleted.
- Removed files, callers on `main` and `develop` of every repository: none on a moving ref. `maana`, `spesix` and `webshop-guenter` pin `deploy-app@v2.9.0` on `main`, `webapp-management-template` pins `tailnet-connect@v2.13.0`; tags are not affected.
- `app-ci.yml` callers on `main` and `develop` of every repository all use `secrets: inherit` (checked again 2026-12-30).
- pre-existing red: fixed with this landing (`test_bounded_adapter_real_small_processes_and_sanitized_stderr`, 0.2 s limit too short for the runner).
- Version tag: v2.25.0 (follows v2.24.0; the "v2.23.0" in Part C is outdated).
- SLOT/GO from the Infra Expertenchat 2026-12-30, valid until 14:00 UTC, on a fully green L1.
- Landed 2026-12-30 as 391224da7224734b524218101a018df807e790d6, tag v2.25.0 on that commit; both `ci-test/WFT-CI-70` refs deleted.
- L2 passed 2026-12-30 in Cinevia on `develop` with shared CI `main` at 7a0e92fffa0ffdb7fae335346ce8f5263db4f851: staging health run 52703427342 green (tailnet probe); CI run 52703505594 green (security, backend, frontend, validate-inputs, image-build).
- Not covered by a run: the Playwright 1.66.1 image of the staging health check, which only the opt-in auth smoke uses and no app switches on; T3 covers it.