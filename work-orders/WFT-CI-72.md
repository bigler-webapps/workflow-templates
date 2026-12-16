# WFT-CI-72 — Staging auth smoke over the tailnet instead of through Cloudflare

WO-Format: 2

# A. Envelope

## Goal & expected outcome
- Ziel: the opt-in auth smoke in `staging-health.yml` reaches the staging origin over the tailnet, the same path the health probe already uses, instead of going through Cloudflare.
- Finding (2026-12-16): the smoke opens `https://<staging domain><login-path>` through public DNS, which goes through Cloudflare. Bot Fight Mode on the zone (re-enabled 2026-12-15 under WM-SEC-55) answers the headless browser with a challenge. As a result the smoke fails for Gustav, survey_app and maana while the apps are healthy. The health probe in the same job is not affected, because it pins the domain to the staging tailnet IPv4 (`--resolve`).
- Expected outcome:
  - On a promotion PR or a manual dispatch, the smoke loads the login page and the requests it triggers for the staging domain from the staging origin over the tailnet.
  - The real host name stays in the request (Host header and TLS SNI), so Traefik routes it to the right app.
  - A healthy app passes and a raw backend code still fails, exactly as today.
- Existing capabilities:
  - The job already joins the tailnet as `tag:ci-health`.
  - The job already resolves `TS_HOST` and `TS_IP`, and probes the origin with `--resolve` and `-k` because the origin presents a Cloudflare origin certificate.
  - The tailnet policy already lets `tag:ci-health` reach staging on tcp:443.

## Scope + non-goals
- In scope:
  - `staging-health.yml`, auth smoke step: requests for the resolved staging domain go to the tailnet IPv4 already resolved in this job.
  - The smoke step runs only when the tailnet probe ran (`HAS_TS == 'true'`). Without tailnet credentials it is skipped with a visible warning, like the probe, and has no Cloudflare fallback.
  - Certificate validation is relaxed for the staging domain only, and only as far as the probe already relaxes it (origin certificate).
  - The smoke's assertions, selectors, image and Playwright version stay unchanged.
- Explicit non-goals / do-not-touch:
  - Cloudflare zone settings and Bot Fight Mode (WM-SEC-55).
  - The tailnet policy.
  - The health probe steps.
  - The callers in Gustav, survey_app, maana, Cinevia and kira. They call `@main` and need no change.
  - `app-ci.yml`, other workflows and the runner.
  - Hosts other than the staging domain: third-party assets keep their normal route.
- Carried: none.

## Tier · precondition / gate
- Tier: 2. New logic in a test/health workflow. It is not a release, publish or deploy job, and it changes no secret, permission, trigger or runner configuration.
- Effort: 2/10.
- Precondition: none. The callers pin `@main`, so the change takes effect for every caller with the landing push.

## Risks
- If the domain mapping does not cover every request the login page makes to the staging domain, part of the traffic still goes through Cloudflare. Bot Fight Mode then fails the smoke, or it passes on a page assembled from two paths.
- If certificate relaxation is applied browser-wide instead of to the staging domain only, third-party requests lose certificate checks. A broader relaxation is out of scope.
- A smoke that becomes green because it is silently skipped would hide a broken login: the skip must stay visible as a warning, as the probe's skip is today.

## Required evidence
- T1: structural tests in `.github/scripts/test_staging_health_auth_smoke.py` (scope `staging-health`). They show that:
  - the smoke runs only when `HAS_TS == 'true'`;
  - requests for the staging domain are mapped to `TS_IP` and not resolved through public DNS;
  - certificate relaxation is limited to the staging domain.
  Each guard gets a mutation case, as the existing tests in that file do.
- Live: one `workflow_dispatch` of `Staging Health` in survey_app on `develop` is green, and its log shows the smoke reaching the login page at the tailnet address with the translated error sentence.

---

# B. Implementation map

## B. Implementation map

- `.github/workflows/staging-health.yml:253-320` — auth smoke step (Playwright in `mcr.microsoft.com/playwright:v1.63.0-noble`, `docker run --network host`, `SMOKE_URL`).
- `.github/workflows/staging-health.yml:109-121` — `HAS_TS` mapping; `:123-129` — skip warning of the probe.
- `.github/workflows/staging-health.yml:139-192` — `TS_HOST` and `TS_IP` resolution (`TS_IP` is in `GITHUB_ENV`).
- `.github/workflows/staging-health.yml:194-220` — probe's `--resolve` and `-k` pattern (the reference for path and certificate handling).
- `.github/scripts/test_staging_health_auth_smoke.py` — structural tests of the smoke (WFT-CI-31), with `auth_step_body()` and mutation cases.
- `.github/scripts/test_staging_health_probe.py` — probe tests; must stay green.
- Environment: the job runs on `ubuntu-latest` (GitHub-hosted); the tailnet joins on that runner, and the container shares its network through `--network host`.
- Test scope: `staging-health` in `project.yaml`.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry through `run-worker.py --wo WFT-CI-72 --repo workflow-templates --area none`, fallback per `orchestrate-codex/references/phase-dispatch.md`.

## Review routing

Tier 2 with new logic: `reviewer` (requirements, engineering, tests lenses), fresh and read-only. No `sec_reviewer` and no `ui_reviewer`.

## Verification

- `tests.py --wo WFT-CI-72 --select` and `acceptance.py` for T1.
- The live evidence: one `gh workflow run "Staging Health" -R bigler-webapps/survey_app --ref develop` after the landing push. It is a free test workflow and reads only the repo's `ts_health_*` secrets. Record the run id in Completion.

## Register + commit

The workflow-templates push to `main` needs no SLOT. Register `in-review` after the landing, `done` after the green live run.

## Gate record

2026-12-16: Written by the Infra Expertenchat after the operator's request ("Würde ich angehen" on the open-WO list).

Gate #1 approved by the operator 2026-12-16 ("Alle drei freigeben", Infra Expertenchat).
## Completion

Tier 2 · tests: staging-health affected set (auth smoke + probe), 30/30 green via `tests.py --wo WFT-CI-72 --select`.

- Implementation: smoke step now `if: inputs.auth-smoke && env.HAS_TS == 'true'`; new visible `::warning` skip step for the no-tailnet case (no Cloudflare fallback). Chromium launches with `--host-resolver-rules=MAP <domain> <TS_IP>` (Host and SNI stay real) and `--ignore-certificate-errors-spki-list=<pin>`; the pin is the SPKI hash of the origin leaf certificate read over the tailnet with the real SNI. No `ignoreHTTPSErrors`, no bare `--ignore-certificate-errors`. Assertions, selectors, image and Playwright version unchanged. The step logs `Smoke target: ... (mapped to <TS_IP> over the tailnet)`.
- Writer: `claude/sonnet effort medium level L2` (codex disabled, no credits; claude_subscription after a fresh `writer-proof.py` run). Fix round: `native writer last resort` (sonnet; codex disabled, claude_subscription proof stale `other_drive_write`, claude_api unfunded). The native import reported `BOUNDARY-VIOLATION: .git/FETCH_HEAD` (a git bookkeeping file touched by a concurrent fetch; the writer had no shell and `git status` shows only the two assigned files plus the two foreign paths); the Orchestrator read the diff in full instead of the import attestation.
- Review round 1 (one round, `review-lenses.py`): requirements agy/gemini-4-hydrogen-medium (no findings); engineering claude/haiku; tests agy/gemini-4-hydrogen-medium. 7 raised, 3 accepted (tests defect x2: missing `-connect` assertion, missing fail-closed guard tests; engineering nit: SPKI comment wording), worst accepted: defect. Rejected: skip step green instead of red (Part A requires a visible warning like the probe), `pipefail` claim (step starts with `set -euo pipefail`), duplicate-gate-test nit x2 (WO requires a mutation case per guard), live-run citation (already planned).
- Accepted fixes joined the landing as a small in-scope change (comment and test-only), see the self-check; no second review round.
- Pin trust: the pin is read from the same tailnet endpoint (trust on first use, same trust as the probe's `-k`), limited to that certificate key; a repo-variable pin was not adopted (out of scope).
- Pre-existing red: none in the staging-health scope. Foreign open paths: `.github/scripts/prebuilt_static_target.py`, `.github/scripts/test_prebuilt_static_target.py` (open WOs CI-10 / WFT-CI-45 / WFT-CI-55 / WFT-CI-57 / WFT-CI-68 / WFT-INF-4); left untouched.
- Part B: accurate.
- Live evidence: `Staging Health` workflow_dispatch in survey_app on `develop`, run 49918136992, green after the landing push (56732ea). Log: `Smoke target: https://staging-survey.bigler-consult.ch/login (mapped to 100.100.1.1 over the tailnet)`, `Login form rendered`, `Error message: "Die Anmeldung ist fehlgeschlagen."`, `SMOKE PASSED: a translated sentence was shown.`; the skip steps were skipped.
- Landing SHAs: ca8bce5 (code), 56732ea (register in-review); closing doc commit marks `done`.
