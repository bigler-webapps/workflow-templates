# WFT-INF-6 — Retire the maintenance composite action and guarded_maintenance.py (pointer stub for WM-INF-230)

## A. Envelope

### Goal and expected outcome

Pointer stub. The authoritative Envelope is `webapp-management/work-orders/WM-INF-230.md` (Gate #1 recorded there, webapp-management@13c148b2); this stub restates only the workflow-templates deliverables. Target repository: `workflow-templates` (`main`). Tier 3, infrastructure lane (host reboots).

After this WO the composite action `.github/actions/maintenance/` and `.github/scripts/guarded_maintenance.py` no longer exist: every host runs its maintenance from a host-local systemd timer installed by Ansible (webapp-management role `host_maintenance`), and no hosted workflow performs host maintenance.

### Scope and non-goals

In scope: delete the composite action and its script, delete or reduce the tests that exist only for them (`test_stack_recovery_callers.py` keeps the restore and deploy parts), and fix the README row and the `base` role comment that name the action.

Not in scope: `guarded_deploy.py`, the restore actions, the `stack_recovery` contract, tags and consumer pins (the Orchestrator owns release; webapp-management no longer references the action, and `webapp-management-template` copies are a separate template WO).

### Tier, precondition

Tier 3. Lands together with, or after, the webapp-management side that removes the only caller (`maintenance.yml`).

### Required evidence

`test_stack_recovery_callers.py` stays green without the maintenance tests; no file under `.github/` references `guarded_maintenance` or `actions/maintenance`.

## B. Implementation map

- Delete: `.github/actions/maintenance/`, `.github/scripts/guarded_maintenance.py`.
- Tests: `.github/scripts/test_stack_recovery_callers.py` (`import guarded_maintenance`, `MaintenanceCallerTests`, `test_maintenance_action_requires_contract_by_default_and_verifies_reboot`).
- Docs: `README.md` row for `actions/maintenance`; comment in `ansible/roles/base/tasks/main.yml`.

## C. Orchestrator only

> Not addressed to the implementer.

Implemented directly by the WM-INF-230 Orchestrator (mechanical deletion). Reviewed in the WM-INF-230 closing round (same payload, cross-repo patch).

## Gate record

Gate #1 approved by the operator 2026-12-07 as part of WM-INF-230 (webapp-management@13c148b2); this pointer stub created by the Orchestrator of WM-INF-230.

## Completion
