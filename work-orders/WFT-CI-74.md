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

## Completion
