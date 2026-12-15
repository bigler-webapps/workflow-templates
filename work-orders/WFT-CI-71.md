# WFT-CI-71 — Runner role: per-slot users, rootless Docker, release slot of its own (pointer to WM-SEC-58)

WO-Format: 2

# A. Envelope

Pointer stub. The authoritative Envelope is `webapp-management/work-orders/WM-SEC-58.md` (S268). Tier 3, infrastructure lane.

Deliverables in this repository (WM-SEC-58 scope items 2-6) in the `github_runner` role and, where needed, the `docker` role:
- Each slot runs as its own system user. No slot user is in the `docker` group.
- Runner binaries, the unit template, the broker script and the issuer client belong to root and are not writable by a slot user.
- A rootless Docker daemon per slot user, reachable by that slot's jobs only. That includes Actions `services:`, `container:` jobs and `docker compose`.
- The slot labels follow the WM-SEC-58 item 4 layout:
  - slots 1 and 2: `self-hosted`, `netcup-ci`, `netcup`, `netcup-bulk`, `netcup-heavy-bulk`;
  - slots 3 and 4: `self-hosted`, `netcup-ci`, `netcup`, `netcup-heavy`;
  - slot 5: exactly `self-hosted`, `netcup-deploy`.
- The slot-5 issuer caller key is readable only by the slot-5 user.
- One flag returns the host to today's rootful layout through the same apply.
- All of it defaults off, so hosts that do not set the new variables are unchanged.

Required evidence: tests in `runner-roles` for each deliverable above, the rollback flag included.

# B. Implementation map

## B. Implementation map

- Full map: `webapp-management/work-orders/WM-SEC-58.md`, Part B, workflow-templates bullet.

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.**

## Gate record

Stub of WM-SEC-58; its Gate record governs.

## Completion
