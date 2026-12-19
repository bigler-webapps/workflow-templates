# WFT-CI-73 — Kuma sync: remove the dead claude-relay derivation (pointer to webapp-management WM-INF-311)

WO-Format: 2

## A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: this repository's part of webapp-management `work-orders/WM-INF-311.md`, which holds the authoritative Envelope.
- Expected outcome: `scripts/kuma_sync.py` no longer derives `claude-relay-<server>` for production auto-monitors; the resulting notification assignment of every monitor is unchanged (declared defaults plus explicit names, protection paths as before); comments no longer describe the relay as a live channel.
- Existing capabilities: the notification resolution and protection paths of `kuma_sync.py` (CI-5, CI-8).

## Scope + non-goals
- In scope: `scripts/kuma_sync.py` and its tests `scripts/tests/test_kuma_sync.py`, `scripts/tests/test_kuma_monitor_policy.py`; a new test scope `kuma-sync` in `project.yaml` (`tests:` block) that runs those two test files, because no declared scope covers `scripts/tests/` today.
- Explicit non-goals / do-not-touch: every other `kuma_sync.py` behaviour; the INF-60 human-channel rule; workflow files.
- Carried: none.

## Tier · precondition / gate
- Tier 2, effort 2/10 (see WM-INF-311).

## Risks
- A production monitor without explicit names and without a resolvable default must not lose its existing Kuma assignment because of this change; the tests show the declared-defaults case and the defaults-missing case.

## Required evidence
- T1: the scoped kuma tests prove that production auto-monitors carry no derived `notification_name`, that the defaults still attach, and that explicit names and the protection paths behave as before.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Derivation: `scripts/kuma_sync.py:843-849` (`prod_relay`) and its third use at `:887`; relay wording in the docstrings at `:44`, `:561-569`, `:624`, `:672`.
- Notification resolution and protection: `scripts/kuma_sync.py:645-720`.
- Tests: `scripts/tests/test_kuma_sync.py:446-640`, `scripts/tests/test_kuma_monitor_policy.py`.
- Declared defaults in the caller: webapp-management `monitoring/notifications.yml` (`cockpit-webhook` default true).
- Test scopes: `project.yaml` `tests:` block (form of the existing `release-actions` scope).

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

See webapp-management `work-orders/WM-INF-311.md` Part C.

## Gate record

Gate #1 approved by the operator 2026-12-19 (Infra Expertenchat local_352c82ad, message "Orchestrator für WM-INF-311 starten"; recorded in webapp-management work-orders/WM-INF-311.md).

## Completion

- Implemented 2026-12-19 by claude_subscription/sonnet (run-worker, area none); Orchestrator fixed one test expectation (`test_valid_project_derivation_preserves_update_idempotence_and_pruning`: no derived relay and no declared defaults in that fixture, so `[[], [], [], []]`).
- `scripts/kuma_sync.py`: `prod_server`/`prod_relay` and both uses removed; relay wording in comments and docstrings made neutral; `_resolve_notification_ids` behaviour unchanged (`relay_ids` renamed `explicit_ids`, warning text "skipping explicit assignment").
- Tests: derivation tests inverted (production auto-monitors and aliases carry no `notification_name`); new tests for declared defaults (`cockpit-webhook` attaches, no warning) and defaults missing (`[]` when resolved, key untouched when the notification list could not be fetched); generic `notification_name` and INF-60 tests use a neutral channel name. New scope `kuma-sync` in `project.yaml`.
- T1: `tests.py --scope kuma-sync --full test-runner`: 155 green, 0 red.
- Outcome note: a production monitor with no explicit names and no declared default now resolves to `notification_ids == []` (CI-8 "nothing declared") where the unresolvable relay name used to leave the existing Kuma assignment untouched. With `cockpit-webhook` declared as default (monitoring/notifications.yml) this does not occur.
- Review: lenses requirements, engineering, tests on agy/gemini-4-hydrogen-medium, one round, no findings.
- pre-existing red: none in the scope. Part B: accurate.
