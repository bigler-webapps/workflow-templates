# WFT-CI-64: Runner roles can retire the default tailscaled and narrow the job sudo (pointer to WM-SEC-41, closes S265)

# A. Envelope

## Goal & expected outcome

Pointer stub for the collection part of `webapp-management/work-orders/WM-SEC-41.md` (the canonical WO, Part 2). The role `tailscale` gains `tailscale_default_daemon_retired` (logout, stop, disable, mask the default `tailscaled`) and the role `github_runner` gains `github_runner_sudo_narrowed` with `github_runner_sudo_commands` (an exact allowlist instead of `NOPASSWD:ALL`, with a guard that rejects shells, interpreters, tailscale, `ALL` and wildcards). Both default to off: every other host is unchanged.

## Scope + non-goals

In scope: `ansible/roles/tailscale`, `ansible/roles/github_runner` (tasks, defaults, READMEs, tests) and a `runner-roles` test scope in `project.yaml`.
Non-goals: `tailscale_mgmt`, `runner_tailnet_binding`, `runner_tailnet_firewall`, actions and reusable workflows, and the foreign uncommitted prebuilt-target files in this repo.

## Tier / precondition

Tier 3 (CI, runner infrastructure, security finding). Gate #1 is the one recorded in WM-SEC-41; Part 2 precondition recorded there on 2026-12-06.

## Risks

A mis-set variable on a runner host removes sudo a job needs or logs out the default daemon. Both are opt-in per host and applied only through the sanctioned apply path after the allowlist is checked by the Infra Expertenchat.

## Required tests + evidence

`python -m pytest ansible/roles/github_runner/tests ansible/roles/tailscale/tests ...` (scope `runner-roles`): retired mode leaves the default daemon stopped, disabled and masked without `tailscale up`; default mode unchanged; the narrowed sudoers renders the exact list and the guard rejects unsafe entries.

## Gate record

- Gate #1 approved by the operator 2026-12-06 under WM-SEC-41 (webapp-management@2354c7d7, click in session local_1e5f212a-77db-4423-a507-983adf826bc4).

## Completion

Landed with WM-SEC-41 Part 2 (canonical WO in webapp-management). Operator-side decision during the work (Infra Expertenchat, measured 19 h runner journal): the job user needs no sudo, so the default allowlist is empty and narrowed + empty removes `/etc/sudoers.d/90-gh-runner`; the sudo tasks live in `github_runner/tasks/sudo.yml` so the retire play can run them alone. Retirement order in the `tailscale` role: start, logout, verify NeedsLogin/NoState, stop, disable, mask; already-masked skips; default mode unmasks.

- Tests: scope `runner-roles` (new, WSL) 223 green.
- Review: round 1 raised 1 blocker (sudoers wildcards) and 4 defects, all fixed by one fix-worker dispatch; closing round 2 raised 8 defects: accepted and fixed (interpreter/systemctl guard replaced by a positive exact-apt-get pattern, check_mode on the masked probe); carried (not fixed, recorded): masked-but-running unit skips retirement (needs a manual mask first), default mode unmasks unconditionally (no-op unless masked), role tests inspect task definitions rather than executing them, non-empty-allowlist branch conditions untested. Worst accepted: defect.
- Residual (sec_review, not fixed here): gh-runner in the docker group is root-equivalent regardless of sudoers.
