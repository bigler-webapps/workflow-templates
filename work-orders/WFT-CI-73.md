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
