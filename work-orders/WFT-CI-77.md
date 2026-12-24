# WFT-CI-77 — Raise the operations-profile runner pin to 2.339.1 (pointer to webapp-management WM-INF-338)

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: this repository's part of webapp-management `work-orders/WM-INF-338.md`, which holds the authoritative Envelope.
- Expected outcome: the inactive operations profile of the `github_runner` role names runner `2.339.1` with its published checksum, and the texts and tests of the role that name the current version agree with it.

## Scope + non-goals
- In scope: the operations-profile version and checksum pin, the role README line that names the version, and the download address and checksum in the operations-profile test.
- Version: `2.339.1`, linux-x64, `sha256:54f810059f43463d2caf9d57fec2fc04fab8f57fd207c6d77be57ff7f07ba11f` (GitHub release API, read 2026-12-24).
- Non-goals / do-not-touch: the CI profile default version, role tasks, slots, labels, issuer, keys, action versions, dated history links and comments that name earlier versions.
- Carried: none

## Tier · precondition / gate
- Tier 3 (runner configuration of the shared CI), as in WM-INF-338.

## Risks
- The pin is inactive; a wrong checksum would fail a later download of the operations profile. The role test names the download address and checksum.

## Required evidence
- The role's own suite (`runner-roles` scope) passes with the new version.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `ansible/roles/github_runner/defaults/main.yml:94-95`: version and checksum of the operations profile.
- `ansible/roles/github_runner/README.md:27`: names the version.
- `ansible/roles/github_runner/tests/test_gh_runner_operations.py:300`: download address and checksum of the operations profile.
- Tests need Linux (scope runner `wsl`).

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

See webapp-management `work-orders/WM-INF-338.md` Part C.

## Gate record

Gate #1 approved by the operator 2026-12-24 (recorded in webapp-management `work-orders/WM-INF-338.md`, commit e47d6a5b); this file mirrors that approval for this repository's part.

## Completion
