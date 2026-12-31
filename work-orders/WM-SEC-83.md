# WM-SEC-83 — production images on a slot that keeps nothing: runner role and build step

WO-Format: 2

# A. Envelope

## Goal & expected outcome
- Part of `webapp-management` WM-SEC-83 (the leading work order, Gate #1 recorded there). This file covers the runner role
  `ansible/roles/github_runner` and the shared build step `publish-backend-image` in this repository.
- The build of one app cannot change the production image of another app (S530), neither through a cache nor through
  left-behind containers, files or processes.
  1. Images that go to production are built on a new slot with its own label, account and Docker daemon. The general slots
     and slot 5 keep their labels and their behaviour.
  2. Nothing survives a job there. Before the new slot registers for a job, the root side has ended every process and
     container of its account and emptied its image store, build cache, home, work folder and the runner folder, where only
     the root-owned distribution stays. This includes processes and files of containers, which belong to the subordinate
     user ids of the account on the host, and what the account left in the temporary folders of the host. The account cannot
     plan anything for later (cron, at). All of this also holds after a cancelled job, a crash and a reboot.
  3. If the reset does not finish completely, the slot does not register. The reason is in the journal as a fixed word; no
     job runs on a slot that was not reset.
  4. A job on the new slot cannot read the key with which registrations for this slot are requested.
  5. The digest in the release manifest comes from the job's own push. If the registry shows another digest under the tag,
     the build fails. Additional images of a release are treated the same way.
  6. A production slot that is offline for longer than the existing runner checks allow is reported by them like any other
     slot.

## Scope + non-goals
- In scope: the role `github_runner` (also for other users of the role: its defaults leave them unchanged), the build step
  behind `publish-backend-image`, their tests and the changelog.
- Carried: none
- Non-goals: runner groups or other GitHub organisation settings; a Docker Hub login; Dockerfiles; the general CI slots 1
  to 4; the issuer and the host configuration (the other two repositories).

## Tier · precondition / gate
- Tier: 3 (CI: runner configuration, publish path).

## Risks
- The reset runs as root and deletes. It accepts exactly the one slot account by its fixed name, follows no link out of its
  folders and refuses anything else.
- A process started again between ending and emptying keeps writing. The order is: end the user manager of the account,
  confirm by control group and by the whole user id range that no process is left, then empty, then start again. The Docker
  daemon is started explicitly, because its activation lies in the emptied home.

## Required evidence
- WM-SEC-83-T1: the role: slot layout and labels, order and refusals of the reset, no registration after a failed reset,
  the caller key is not readable for the slot account, no cron or at for it, files and processes of the subordinate user
  ids are covered, unchanged result for slots 1 to 5.
- WM-SEC-83-T4: the build step: the digest of the own push is used, a different digest in the registry ends the build, the
  additional images of a release are treated the same way.

---

# B. Implementation map

- `ansible/roles/github_runner/`: `templates/gh-runner@.service.j2`, `templates/jit-config.sh.j2`,
  `templates/ci-issue-jit.py.j2`, `tasks/slot-policy.yml`, `tasks/slot-users.yml`, `tasks/slot-docker.yml`,
  `tasks/slot-runner.yml`, `tasks/slot-transition.yml`, `tasks/ci.yml`, `files/allocate-subids.py`, `files/dockerd-slot`,
  `files/gh-runner-docker.service`, `defaults/main.yml`, `tests/`.
- `.github/scripts/release_build.py` and its tests `.github/scripts/test_release_build_*.py` (scope `release-actions`).
- `CHANGELOG.md`.

---

# C. Orchestrator only

## Gate record

Gate #1 approved by the operator 2026-12-31 (recorded in `webapp-management` WM-SEC-83, webapp-management@0f517bb7).

## Completion

Done 2026-12-31. Landed as 72b0add, released as tag v2.26.0 (408ca72). Applied on the runner host at webapp-management 1a4fed32; L1 (run 52925906882) and L2 passed. Tests: runner roles 279/279, release actions 74/74.

Review: 40 raised, 25 accepted, worst accepted: defect; second round for six or more accepted defects.

Full record, runs and lessons: `webapp-management/work-orders/WM-SEC-83.md` (721931b1). Still open there, not here: the switch of the apps with the weekly round and L3.

Part B: accurate
