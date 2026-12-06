# WFT-CI-44 — Staging health probes without the deploy identity (closes S270)

# A. Envelope

**Goal.** Close S270 from the 2026-10-17 estate audit (`webapp-management/SECURITY_FINDINGS.md`). Expected
outcome: the pull-request-triggered staging health check never receives the OAuth client that mints
`tag:ci-deploy`; its probes use their own identity that can only reach staging over HTTPS.

**Background (from the finding).** `.github/workflows/staging-health.yml` runs with `environment: staging`,
joins the tailnet through `tailnet-connect` with `ts_tag: tag:ci-deploy`, then SSHes as `deploy` to the staging
host and curls the origin there. The apps call it on `pull_request` to `main` with `secrets: inherit`. A
same-repo PR that edits the caller runs with the PR's version and can exfiltrate the OAuth secret, which mints a
`tag:ci-deploy` node (deploy SSH to production) from anywhere, also after WM-SEC-8.

**Scope.**
1. The health probes join the tailnet as `tag:ci-health` with a separate OAuth client and probe the staging
   origin over the tailnet on HTTPS, without SSH. `tag:ci-health` reaches only staging hosts, only on TCP 443.
2. The reusable workflow no longer uses the deploy-capable OAuth client or `environment: staging`. The new
   client's secrets are declared in `secrets.yaml` and synced (per app or once centrally, whichever the
   existing secret flow supports).
3. Operator steps, written out in the WO's runbook text: create the OAuth client for `tag:ci-health`; add the tag
   owner, a grant `tag:ci-health` → `tag:server-stage` `tcp:443` and policy tests (accept 443; deny 22; deny
   `tag:server-prod`); create the Proton entry.

**Residual (not fixed here).** Someone with write access to an app repo can still reference
`environment: staging` in a workflow on their own branch; environment branch policies stay out of scope.

**Non-goals / do not touch.** Environment branch policies; the opt-in auth smoke unless it uses the tailnet;
deploy workflows.

**Risks.** Health checks going red on every PR during the switch; HTTPS over the tailnet must reach the right
host name and certificate (`--resolve`); WM-SEC-9 must keep allowing the tailnet on 443.

**Required tests (write as part of the implementation).**
- `staging-health` passes `tag:ci-health` and the new secrets, never `tag:ci-deploy` or the old client, and has
  no `environment: staging`.
- The probe step makes no SSH call.
- A `ci-test` run against one app's staging is green.

**Target repo.** `workflow-templates`, branch `main`. **Tier 3** (CI, credentials).

# B. Implementation map — ADDRESSED TO THE IMPLEMENTER

## Context package

Work from this package; open only the named files. Absolute root: `C:\Users\Micha Bigler\Documents\webapps\workflow-templates` (branch `main`). Another agent is editing `ansible/roles/ufw/` in this same tree: do not touch it. The Orchestrator writes the operator runbook (webapp-management) and handles pushes and proofs.

### Files

1. **`.github/workflows/staging-health.yml`** (reusable workflow, `on: workflow_call`). Today: secrets `ts_oauth_client_id` / `ts_oauth_secret`; job `probe` has `environment: staging` (with a long comment explaining why); step "Map Tailscale credentials" (sets `HAS_TS`); "Ensure tailnet" uses `./.github/actions/tailnet-connect@main` with `ts_tag: tag:ci-deploy`; "Resolve Tailscale SSH host"; "Pre-flight SSH check" (ssh deploy@host true); "Probe /api/healthz via Tailnet" which SSHes to the staging host and runs `curl --resolve <domain>:443:127.0.0.1` there; then the opt-in "Auth smoke" step (docker + Playwright against the public domain).
2. **New test `.github/scripts/test_staging_health_probe.py`** (pytest/unittest; read `.github/scripts/test_staging_health_auth_smoke.py` for how the workflow file is loaded and asserted; keep that existing test file green and untouched).

### Required change

- **Identity.** The workflow no longer uses the deploy-capable OAuth client or the `staging` environment. Rename the two workflow secrets to `ts_health_oauth_client_id` and `ts_health_oauth_secret` (required: false, descriptions updated: an OAuth client that can only mint `tag:ci-health`), remove `environment: staging` and its comment block (replace it by a short comment: the job reads repository/organisation secrets only, never an environment, so a branch-edited caller cannot reach a deploy-capable identity), pass these two secrets to the "Map Tailscale credentials" step and to `tailnet-connect`, and set `ts_tag: tag:ci-health`. `tag:ci-deploy`, `ts_oauth_client_id`, `ts_oauth_secret` and `TS_OAUTH_*` must no longer appear anywhere in the file. The "skip green when the credentials are absent" behaviour stays (update its messages to the new secret names, written in upper case as callers know them: `TS_HEALTH_OAUTH_CLIENT_ID` / `TS_HEALTH_OAUTH_SECRET`).
- **No SSH.** Delete the "Pre-flight SSH check" step and the SSH call in the probe. Keep "Resolve Tailscale SSH host" but rename it to resolve the staging TAILNET HOST NAME (same logic, same `TS_HOST` output; the inputs `ssh_user` and `ssh_host` are kept for caller compatibility but unused: mark `ssh_user` as deprecated and ignored in its description; do not remove either input, callers pass them). Add a step that resolves the host's tailnet IPv4: `tailscale ip -4 "$TS_HOST"` (the action puts the CLI on PATH; the warm-daemon path may need `sudo -n tailscale`, mirror the fallback used in `.github/actions/tailnet-connect/action.yml`), retry a few times, fail with a clear message if empty, export `TS_IP` via `GITHUB_ENV`; validate it matches an IPv4 shape before using it.
- **Probe.** Run `curl` directly from the runner over the tailnet: `curl -s -k --max-time 15 -w '\n%{http_code}' --resolve "${DOMAIN}:443:${TS_IP}" "https://${DOMAIN}${HEALTH_PATH}"` inside the same retry loop with the same success rule (HTTP 200 and `.status == "ok"`), same output format. Keep all inputs going through `env:` (no `${{ }}` inside `run:` bodies). `-k` stays (the origin presents an origin certificate for the domain; document that in the existing comment, replacing the SSH wording).
- **Do not change** the "Resolve staging domain" step, the opt-in auth-smoke step, the input names/defaults, or `permissions`.

### Tests

New file asserts, on the parsed workflow and its text: the job has no `environment` key; the secrets declared are exactly `ts_health_oauth_client_id` and `ts_health_oauth_secret`; the `tailnet-connect` step passes `ts_tag: tag:ci-health` and the new secrets; none of `tag:ci-deploy`, `ts_oauth_client_id`, `ts_oauth_secret`, `TS_OAUTH` appears in the file; no `run:` body contains `ssh ` or `ssh\n` as a command (assert on a tokenised check, e.g. no line whose first token is `ssh`, and no `-o StrictHostKeyChecking`); the probe step runs `curl` with `--resolve "${DOMAIN}:443:${TS_IP}"`; no `run:` body contains `${{` (inputs only via `env:`); `ssh_user` and `ssh_host` inputs still exist. Also an executable check of the probe loop: extract the probe step's `run:` body, run it under bash (skip if no bash) with a stub `curl` on PATH that prints a body and a status code (a) 200 + `{"status":"ok"}` -> exit 0, (b) 200 + `{"status":"degraded"}` for all attempts -> exit 1, (c) 503 -> exit 1, with `MAX_RETRIES=2 RETRY_INTERVAL=0` and a stub `sleep`; assert the stub saw `--resolve` with the IP. Run once: `python -m pytest .github/scripts/test_staging_health_probe.py -q --tb=short` from the repository root.

### Do not touch

`tailnet-connect`, deploy actions, `app-ci.yml`, any app repo, `WORK_ORDERS.md`, `ansible/`. No tag.

## Target working directory (absolute)

`C:\Users\Micha Bigler\Documents\webapps\workflow-templates`

## Preamble

The text above is the COMPLETE spec — the committed WO file's content, not a plan to refine; there is no separate plan file. Read the nearest `AGENTS.md` ONLY for conventions. Stay in scope; do not update `MEMORY.md`. **Do NOT edit `WORK_ORDERS.md` — the register row and the review verdicts are the orchestrator's alone.** **Your tools are for editing source and test files and for running the test you wrote — nothing else.** Do NOT install dependencies, touch a lockfile, run a package manager, or tidy up stray files; if something blocks you, stop and report `RESULT: BLOCKED <reason>`. Do NOT `git add`/`commit`/`push` — leave every change uncommitted for the orchestrator's independent review. WRITE the tests AND RUN them once — the only test run you do; the orchestrator's run is the gate. Use explicit UTF-8 file I/O.

Narrate continuously: a `PLAN: <step1> | <step2> | ...` line up front, then a single-line `PROGRESS: [<n>/<total>] <present-tense action>` before every relevant action, and exactly one final `RESULT: DONE|BLOCKED <reason>`.

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> Implementer: STOP here. Integration, verification, reviews and git belong to the Orchestrator.

Source: night audit 2026-10-17, S270; requirements round in session
`local_4987837b-7646-4b63-b3ab-1fd970f129bd`. Report back to: `local_4987837b-7646-4b63-b3ab-1fd970f129bd`.

## Gate record

Gate #1 approved by the operator 2026-10-17 (work-orders/archive/WORK_ORDERS-until-2026-11-16.md). Orchestrator started 2026-12-06 from the Infra Expertenchat handover (local_1e5f212a-77db-4423-a507-983adf826bc4). Extension 2026-12-06: per-repo repository secrets in all callers (not org secrets, Free plan) and one hosted staging-health run per caller, decided by the operator and relayed by the Infra Expertenchat (session message); musiknoten deletes its staging-health.yml instead (operator confirmed in this session).

## Completion

**Status 2026-12-06: implemented, reviewed, tested; NOT landed.** Landing waits for the operator steps in webapp-management docs/TAILNET_POLICY_RUNBOOK.md section 3 (tag owner, grant, policy tests, OAuth client, Proton entries, org secrets). Reason: callers use `@main`, so landing earlier turns every staging health gate into a skipped (green, warned) gate until the secrets exist, and the required ci-test proof needs them anyway.

Adopted the pre-existing uncommitted diff (staging-health.yml, test_staging_health_probe.py) after checking it against the Envelope. Foreign paths left untouched: prebuilt_static_target.py, test_prebuilt_static_target.py, docs/prebuilt-target-executor.md.

- Diff vs Part A: (1) matches; (2) one addition, the probe job is pinned to `ubuntu-latest` and the `runs-on` input is deprecated and ignored (operator-endorsed in WM-SEC-41 and the runbook; the shared self-hosted runner has one default daemon that carries tag:ci-deploy, so a self-hosted probe would reuse the deploy identity); (3) not done: secrets.yaml declarations (org secrets via `secrets: inherit`, no per-app declaration needed), ci-test proof (needs operator steps).
- Also: skip step emits a `::warning` annotation; `project.yaml` gains scope `staging-health` (new test + existing auth-smoke test).
- Tests: `tests.py --scope staging-health` PASS 24/24 (after the test fix); all other workflow-templates scopes PASS.
- Review round 1 (infra lane): envelope, regression, duplication, tests, sec_review on gpt-6.1-terra / gpt-6-luna. 4 raised, 1 accepted (tests: tailscale stub ignored its arguments; fixed, test-only, self-checked, joins landing). Rejected: envelope runs-on (deliberate, see above), regression skipped-gate window (by design, mitigated by landing after operator steps). sec_review: none.

Part B: accurate (Part B was filled by the Orchestrator-side handover; no errors found).

### Update 2026-12-06 (landing and proof)

- Landed: 6398797, 23686d2 (c3bc365 pushed along). Operator steps done; cockpit proof run 47634756015 SKIPPED the probe: the org is on the Free plan and its callers are private repos, so organisation secrets never reach them (organization-secrets total_count 0).
- Envelope deviation: organisation secrets were tried first; the secrets are instead declared per caller in secrets.yaml (`target_scope: repo`, `exclude_from_env: true`, source `proton://webapp-management/ci-tokens/ts_health_oauth_*`) and synced with `sync-secrets` (repository secrets reach the job through `secrets: inherit`). Per-repo stubs, Tier 1, landed on develop: CP-CI-9 (cockpit), KIRA-CI-8, GUS-CI-9 (Gustav), PG-CI-26 (Photogallery), MAANA-CI-13, HRAM-CI-34, SPX-CI-9 (spesix), WSG-CI-8 (webshop-guenter), CIN-CI-14 (Cinevia). The organisation secrets may stay.
- Proof: cockpit run 47635764226 (workflow_dispatch, main) green with the probe actually executed: Ensure tailnet as tag:ci-health, Resolve staging tailnet IPv4, Probe /api/healthz via Tailnet all success, Skip step skipped.
- Closed 2026-12-06: all 17 callers have a green hosted run with the probe executed (Skip skipped, Resolve staging tailnet IPv4 and Probe success). Run IDs: cockpit 47635764226, kira 47653528689, Gustav 47653886421, Photogallery 47654123227, maana 47654273905, hram 47655298025, spesix 47655868578 (develop), webshop-guenter 47655878798 (develop), Cinevia 47656046489 (develop), bigler-consult 47655793154, fitness-monitor 47655805429, hpc-bridge 47655815124, innoservice 47656348955 (develop), jg-ferien 47676909282 (develop), kerzenziehen 47676913113 (develop), reimbursements 47676917204 (develop), survey_app 47676921230 (develop), survey_contact_app 47677279151 (develop). Further stubs: BCO-CI-12, FM-CI-5, HPC-CI-6, INNO-CI-8, JG-CI-12, KZ-CI-7, RMB-CI-11, SVA-CI-12, SCA-CI-6; musiknoten MUS-CI-5 (workflow deleted). The spesix, webshop-guenter and Cinevia repoints were landed by WM-SEC-41 (SPX-CI-8 b307b6b, WSG-CI-7 6628e20, CIN-CI-13 e69d5ce), so their proofs ran on develop; a main-ref dispatch there still runs the old pinned workflow until promotion.
