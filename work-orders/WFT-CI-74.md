# WFT-CI-74 — pip-audit really audits what the app image installs

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: the shared CI checks the Python packages an app really installs, for every app, instead of staying green without having checked anything.
- Today `app-ci.yml` runs `pip-audit -r backend/requirements.txt`. For apps that install with `uv-overrides.txt` (cockpit, Photogallery) that set cannot be resolved, so nothing is audited; hram could not be resolved in October either, cause unknown. The report-only wrapper turns the error into a warning and the job stays green. pip-audit itself is installed unpinned.
- Expected outcome:
  1. The audited set equals what the app's image installs, including overrides and constraints.
  2. An audit that cannot run or cannot resolve fails the job, in report-only and in blocking mode (operator decision of 2026-10-05, taken over from WFT-CI-34).
  3. Findings stay a warning by default; `pip-audit-blocking` keeps its default `false`, and Gustav's `true` keeps blocking.
  4. The warning names the affected packages and advisories, so it can be read without opening the full log.
  5. pip-audit is installed at an exact version.
- Existing capabilities: the `security` job of `app-ci.yml` with its Python setup, structural tests in `test_app_ci_security_gates.py`.

## Scope + non-goals
- In scope: the pip-audit step of `app-ci.yml`, the description of its input, its structural tests and a `project.yaml` test scope for them (today they are in none), a `CHANGELOG.md` entry.
- Non-goals: blocking by default (WFT-CI-34, decided after the first real results), an ignore list, the pnpm audit, bandit and ruff, any app repository.
- Carried: none

## Tier · precondition / gate
- Tier: 3 — the shared workflow every app calls from `@main`; the change can turn every app's CI red at once.
- Precondition: none. Before landing, the audit set of every calling app resolves with the new step (E1).

## Risks
- Outcome 2 can turn an app red that was green without an audit. E1 finds these apps before the landing.
- An outage of the package index or the advisory service fails the job. That follows from outcome 2; a rerun is the remedy.

## Required evidence
- E1: for every app that calls `app-ci.yml`, the new audit runs to its end on the app's current `develop`; a table lists the app, the number of audited packages and the advisories found. It is the basis for the WFT-CI-34 decision.
- E2: structural tests: exact pin; a failed audit run fails the step in both modes; a finding only warns in the default mode. Each is shown to fail on a mutated copy.
- E3: CI runs on `ci-test` refs, both sides: one app with `uv-overrides.txt` and one without are audited; a known vulnerable pin gives a warning and a green job; an unresolvable set gives a red job.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- **Audit step:** `.github/workflows/app-ci.yml:550-568` (step), `:65-75` (input `pip-audit-blocking`), `:112-116` (Python for the security job).
- **Structural tests:** `.github/scripts/test_app_ci_security_gates.py` (asserts today's report-only line byte for byte, `:38-41`, `:46`).
- **How apps install:** `cockpit/backend/Dockerfile:73-81` and `Photogallery/backend/Dockerfile:59-66` (`uv pip install --overrides uv-overrides.txt -r requirements.txt`); all others `uv pip install -r requirements.txt`.
- **Environment constraints:** the security job runs on the input `runs-on` (self-hosted or hosted), the audit reads `backend/requirements.txt` only when it exists, and the workflow stays `workflow_call`-only.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.**

- One package with `webapp-template/work-orders/TPL-CI-2.md`: one Orchestrator session, one review round per repository.
- Replaces `webapp-management` WM-INF-247. WFT-CI-34 keeps only the change of the default and starts after this work order.
- `workflow-templates` has foreign uncommitted changes in `prebuilt_static_target.py` and its test (seen 2026-12-22): do not stage them.
- E1 reads app checkouts only. An app whose set does not resolve is reported to the Infra Expertenchat before the landing.
- Push needs a SLOT from the Infra Expertenchat.

## Gate record

Gate #1 approved by the operator 2026-12-22 (Infra Expertenchat local_352c82ad, message "B4 und Ausrollen freigeben, starten"); one package with TPL-CI-2, one Orchestrator session.

2026-12-22, Operator (answer in the Orchestrator session): approved that the `security` job receives `HRAM_ENGINE_READ_TOKEN` and `VITE_APP_MUI_LICENSE_KEY` to build the app image for the audit.

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| WFT-CI-74-T1 | T | pass | 2026-12-22 12:35 | .claude/scratch/acceptance-WFT-CI-74 @b46c1c2+6f91221e; scope app-ci-e2e, 18 tests; wall 16.14s; reported test time 6.87s; files/classes: .github.scripts.test_app_ci_security_gates.WftCi23BanditLiveMutationTest 6.84s, .github.scripts.test_app_ci_security_gates.WftCi23StructuralTests 0.04s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate app-ci-e2e: affected set GREEN listed 40 green 40 red 0 flaky-known 0 (source: .claude/scratch/test-gate/workflow-templates/WFT-CI-74/app-ci-e2e.json)
- Acceptance: 1 pass, 0 fail, 0 unclear (source: workflow-templates/work-orders/WFT-CI-74.md, acceptance block)
- Review: claude/haiku, claude/sonnet · lenses: requirements, engineering, tests, sec_review · 48 raised · 24 accepted · worst accepted: blocker (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-WFT-CI-74-r1/collected.json, .claude/scratch/review-WFT-CI-74-r2/collected.json)
- Findings not accepted: db8d34ee unknown by_design; daf15f59 unknown by_design; b19cbe09 unknown by_design; 842c3294 unknown by_design; e6ee68cf nit by_design; 80aceb7c nit by_design; f55f0906 nit by_design; f6dcdc8f nit by_design; 76b1ee8e none-for-rejected already_handled; aa426cb9 none-for-rejected by_design; 05923ba6 none-for-rejected by_design; f567fa31 none-for-rejected already_handled; 7b5a678a none-for-rejected by_design; c2eb28d8 none-for-rejected already_handled; c892a619 none-for-rejected incorrect; 4cb21131 none-for-rejected incorrect; e7dd01bc none-for-rejected by_design; 9be45be4 none-for-rejected by_design; 1f320dc0 none-for-rejected already_handled; 4feec512 none-for-rejected by_design; 4b825ffd none-for-rejected out_of_scope; 7935cc2f none-for-rejected by_design; 8b5a5bc9 none-for-rejected duplicate; c1e99126 none-for-rejected already_handled. Reasons: the build secrets are approved (gate record); VCS and skipped packages have no advisory entry and are listed by name; the requirement cross-check and the Dockerfile requirement are deliberate fail-closed rules that E1 covers; the reviewers saw the diff only (Part B and gate record exist)
- Carried: opened 1700c6f5, 37c69393, fceee094, 4fd5bada, 999b30bf, e39861eb, 234cf4c8, 6a50ffcd, 7c786d0b, 1e66c963, a132ecfe, 52dfe8d2; resolved none (source: workflow-templates/work-orders/carried.md)
- Runtime/model: claude/haiku, claude/sonnet
- Part B: errors: incomplete; it missed that apps install from git pins and build stages with their own resolver (hram), which made a re-resolving audit unworkable, and did not name the build secrets (found by the implementer run and the review)
- Lessons learned: audit what the built image contains instead of re-implementing the Dockerfile's install; a shared step that needs a build secret needs that secret named in the Envelope; check each app's CI token health before making a silent step fail loudly
<!-- closeout:end -->
How it works: the `security` job builds the app's final image (`--output type=tar`, no container, no tag), reads the installed distributions from the stream and audits them per install directory with `pip-audit==2.10.1`. Every requirement name in `backend/requirements.txt` must be present in the image. The step runs last and also after a failed earlier check.

E1 (2026-12-22, each app's `origin/develop`, webapp-template `origin/main`; the step as committed here, run locally with a real image build):

| App | Audited packages | Advisories | Affected packages (advisories) |
|---|---|---|---|
| webapp-template | 42 | 14 | django 6.1.2 (11), djangorestframework 3.18.1 (3) |
| cockpit | 162 | 0 | - |
| kerzenziehen | 47 | 0 | - |
| musiknoten | 45 | 43 | pillow 12.3.0 (43) |
| hram (CI run 51053287246) | 106 | 1 | pillow 13.0.0 (1) |
| bigler-consult | 70 | 4 | djangorestframework 3.18.1 (3), pillow 13.0.0 (1) |
| Cinevia | 73 | 14 | brotli 1.1.0 (3), gdal 3.10.3 (10), pillow 13.0.0 (1) |
| fitness-monitor | 47 | 0 | - |
| fundus | 44 | 18 | django 6.1.1 (15), djangorestframework 3.18.1 (3) |
| Gustav | 54 | 0 | - |
| hpc-bridge | 61 | 10 | django 6.1.3 (7), djangorestframework 3.18.1 (3) |
| innoservice | 59 | 1 | pillow 13.0.0 (1) |
| jg-ferien | 86 | 1 | pillow 13.0.0 (1) |
| kira | 42 | 0 | - |
| maana | 85 | 5 | mcp 1.29.0 (5) |
| Photogallery | 63 | 8 | pillow 13.0.0 (1), pip 25.0.1 (7) |
| reimbursements | 69 | 1 | pillow 13.0.0 (1) |
| spesix | 95 | 1 | pillow 13.0.0 (1) |
| survey_app | 65 | 0 | - |
| survey_contact_app | 47 | 0 | - |
| webshop-guenter | 80 | 43 | pillow 12.3.0 (43) |

Not audited: `scoreextract` in musiknoten and `hram-engine` in hram (not published releases). The one blocking caller, Gustav, has no advisory.

E3 (2026-12-22, `ci-test/WFT-CI-74` in workflow-templates and the apps, self-hosted runners):

- cockpit (uv-overrides), run 51048582366, pin `sqlparse==0.5.0`: `security` green, `::warning` naming `sqlparse 0.5.0` with 6 advisories.
- cockpit, run 51047845882, pin `sqlparse==0.4.4` (unsatisfiable with Django 6.1.4): `security` red, "the audit did not run completely: docker build failed".
- kerzenziehen (no overrides), run 51048643354, unchanged set: audit ran, "No known vulnerabilities found", `security` green.
- hram (no overrides, private engine), run 51053287246: `security` green, 106 packages in two install directories, `::warning` naming `pillow 13.0.0`, `hram-engine` listed as not audited.
- `security` job duration: cockpit 127 s (41 s before), kerzenziehen 84 s, hram 89 s (40 s before).

The first hram runs failed because the CI token for the private engine package had been deleted on 2026-12-21/22 (the unchanged `ci / image-build` job on hram `develop` failed the same way, run 51017105232). The operator replaced it; run 51053287246 is with the new token.
