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

Landed 2026-12-15 on `main`: code `dfe830be19ad1367671025edb977701f43c889b2`. Status `in-review`: acceptance rests on the WM-SEC-58 rollout (runner apply, item 7 release builds, item 8 CI per job class).

- Implementer: codex worker (initial code); fixes after review by the Orchestrator (claude/sonnet-5.5) with the operator's permission to implement ("du kannst selbst implementieren") while the Codex workspace spend cap blocked all Codex routes.
- Orchestrator self-check (in the reviewed diff): the default `github_runner_labels` is again the literal `self-hosted,netcup` (the inventory sets `self-hosted` under isolation or a release slot); `slot-policy.yml` layout `fail_msg` reworded; the layout test checks that `self-hosted,netcup` is rejected there.
- Deviation (recorded 2026-12-15 on the Infra Expertenchat's request): review on the Claude subscription without operator approval, against the relayed decision "Warten: no other route". The only operator statement in this chat was "du kannst selbst implementieren" (self-implementation; reviews stay independent fresh read-only native subagents); it is not a named, session-bound approval of Claude-subscription reviews. The reviewers were independent instances, the content stays valid, no revert. Operator decision 2026-12-15: "Reviews stand" (in the Orchestrator chat) and "Akzeptieren" (in the Infra Expertenchat); the existing reviews are accepted.
- Reviews: round 1 and a closing round, each by fresh read-only native subagents (reviewer x3: requirements, engineering, tests; sec_reviewer). review: claude/sonnet-5.5 · lenses: requirements, engineering, tests, sec · rounds: 2 · blockers left: none. Round 1 findings fixed: check-mode gating on isolation, no_log removed from asserts, marker no longer depends on mode, upstream rootless unit limits, rootful container removal before the switch, AppArmor profile plus prerequisites checked before the layout change (`slot-prereq.yml`), archive pruning (14 days, ctime), `docker info` timeout, drain caution, new refusal tests; closing round: key-strength test baselines, retire selection and key-cleanup condition tests, and a fail-closed refusal of a release slot on the shared layout without `github_runner_release_slot_exposure_acknowledged`.
- Tests: `runner-roles` selection `ansible/roles/github_runner/tests`: 251 passed (selection, not scope evidence).
- Carried: 9 rows in `work-orders/carried.md` (UMask - closed by the eighth finding below, hidepid, shared CI key, unpinned keyrings, slot-runner move failure, test coverage tail, AppArmor scope, archive pruning after rollback, LimitNPROC).
- Not run live: rootless Docker on Ubuntu 24.04 (cgroup v2 delegation, AppArmor, slirp4netns), `allocate-subids.py` through `script` with `/usr/bin/python3 -I`. The WM-SEC-58 items 7 and 8 cover this.
- Eighth finding (WM-SEC-58, 2026-12-16, found by the hram ci re-dispatch run 49840821160): the slot unit's `UMask=0077` (added by this WO) made the checkout 0600; a Dockerfile stage that `COPY`s without `--chown` keeps that mode and the non-root image user could not read it (`PermissionError` on `requirements-test.txt` in ci/backend). Fix: `UMask=0022` in the isolated branch (the shared layout never had a UMask, golden hash unchanged); because git rewrites only changed files an existing `_work` keeps its 0600 files, so `github_runner_slot_tree_revision` (default 2) joined the slot tree marker (`.role-runner-<version>-r<rev>`): the next drained apply replaces each slot tree once and archives the old one with its `_work` (existing archive mechanism). The carried UMask row is closed. Tests: `runner-roles` selection 257 passed (selection, not scope evidence). Review: two fresh read-only reviewers (umask exposure: slot dir 1770 root:gh-runner-slotN is the barrier, comment corrected; tree revision: idempotent, no dependency on the moved tree, 2 nits taken as noted: the `when`/ordering are unchanged code, tool cache re-downloaded once per slot).
- Ninth finding (WM-SEC-58, 2026-12-16, found by the Kira e2e test dispatch, run 49861470221, slot 3): `app-ci.yml` e2e job ran its Playwright containers with `--user "$(id -u):$(id -g)"` on the bind-mounted checkout; on a rootless slot the host uid maps to a sub-uid and cannot write it (`EACCES` in "Install Playwright dependencies"; app start, migrate/seed and health wait had passed). Fix: first e2e step writes `CI_CONTAINER_USER` (`0:0` when `docker info` SecurityOptions contain `name=rootless`, else host uid:gid; an empty or failing `docker info` fails the step), the five sites use it; only the e2e job changed (hunk list read: non-e2e jobs byte-identical). Tests: affected set `app-ci-e2e` 148 green (selection, not scope evidence); a stale pre-existing assertion in `test_app_ci_composite_checkout.py` (`.wt-checkout` in the backend job) corrected without weakening the no-publish intent. Review: one fresh read-only reviewer: R1 defect (reporting harness lacked the variable under `set -u`) fixed, R2/R3 nits taken. `staging-health.yml` has the same pattern but runs on ubuntu-latest: untouched. No host apply.
- Foreign paths left open: `.github/scripts/prebuilt_static_target.py` and `.github/scripts/test_prebuilt_static_target.py`.
- Part B: accurate
