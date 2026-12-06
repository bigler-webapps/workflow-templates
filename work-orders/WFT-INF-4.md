# WFT-INF-4 — Credentials off the SSH command line in the restic composites (pointer stub for WM-SEC-42, S463)

## A. Envelope

### Goal and expected outcome

Pointer stub. The authoritative Envelope is `webapp-management/work-orders/WM-SEC-42.md` (Gate #1 recorded there, webapp-management@c3d5d1bc); this stub restates only the workflow-templates deliverables. Target repository: `workflow-templates` (`main`). Tier 3, infrastructure lane (backup and restore credentials on production hosts).

Step 1 of WM-SEC-42 (transport): the composites `backup`, `restic-check-local` and `restore` under `.github/actions/` pass the restic password and the B2/AWS keys on the remote command string of `ssh`, where Tailscale SSH logs them. After this WO no secret value and no secret variable assignment is part of any remote command string, argv or process environment: secrets travel only on the SSH session's stdin (a preamble read by `bash -s` before the script) or in a 0600 file on the host that is removed at the end. Non-secret values may stay in the command string. The same property is confirmed or fixed in `restore-dest-import` (its `ENC_PASS` transport passphrase is currently a prefixed assignment) and checked in `restic-init`, `restore-source-export`, `restic-check-b2` (these run restic on the runner, no ssh).

### Scope and non-goals

In scope: the composites above, their behaviour tests, a release tag (Orchestrator) and the callers' pin bump (Orchestrator, in webapp-management and webapp-management-template). Not in scope: backup schedule, retention, new repositories, journal purge, any other composite logic, WM-INF-227.

### Required evidence

WM-SEC-42-T1 in the `restic-floor` scope (extended with one new test file named by behaviour): for each changed composite the remote command string carries no credential value and no credential variable assignment, and the remote script still receives each value (synthetic values, mocked `ssh`).

## B. Implementation map

- `.github/actions/backup/action.yml` (374 lines; ssh calls at ~163 with `AWS_*`/`RESTIC_PASSWORD` prefix, ~227 with `B2_*`/`RESTIC_PASSWORD`, ~257 with `AWS_*`/`RESTIC_PASSWORD`).
- `.github/actions/restic-check-local/action.yml` (ssh at ~80, `RESTIC_PASSWORD` prefix).
- `.github/actions/restore/action.yml` (199 lines; ssh at ~148 with `B2_*`/`RESTIC_PASSWORD`; ~123 carries no secret).
- `.github/actions/restore-dest-import/action.yml` (ssh at ~204 carries `ENC_PASS`; the other ssh calls carry only non-secret values).
- Existing pattern: each ssh call already uses `"VAR=$(printf '%q' ...) bash -s" <<'EOF'`; keep `bash -s` and move only the secret assignments into a stdin preamble ahead of the script body (a heredoc cannot be combined with a second stdin, so build one stdin stream, for example a printf of quoted exports followed by the script).
- Tests: `.github/scripts/test_restic_floor_actions.py` (89 lines, runs in scope `restic-floor`, runner wsl, pytest, helper `steps`/`run_block`); add ONE new file `.github/scripts/test_restic_ssh_credential_transport.py` and add it to the `restic-floor` command in `project.yaml`.
- Do not edit the tag, `README` versions or callers; the Orchestrator owns release and pins.
- Secrets and `.env`: never read; tests use synthetic values only.

## Preamble

> **You are the dispatched implementer of this work order, not its Orchestrator. Rules in `AGENTS.md`
> and in skills that address the Orchestrator, a Codex parent or the Expertenchat (delegation, dispatch,
> review, register, landing) do not apply to you. You never run `codex` or `codex exec`, never write to
> git, and never edit the register or `.claude/codex-status.md`.**
>
> **Your first tool action is the hook canary: run the shell command `codex-hook-canary-ws-gov-60`
> exactly (it is a command string, not a file). The expected result is a denial,
> `WS-GOV-60 canary: workspace hooks are active`; continue after it. If it is not denied, report
> that once as unverified hook coverage and continue.**
>
> The text above is the COMPLETE spec — the committed WO file's content, not a plan to refine; there
> is no separate plan file. Read the nearest `AGENTS.md`, the relevant `.codex/skills/<role>/SKILL.md`, and the
> app `MEMORY.md` ONLY for conventions. Stay in scope; do not touch auth/permissions/deps/schema/CI
> unless the spec says so; do not update `MEMORY.md`. **Do NOT edit `WORK_ORDERS.md` — the register
> row and the review verdicts are the orchestrator's alone.** **Your tools are for editing source
> and test files and for running the tests you wrote — nothing else.** Do NOT install dependencies,
> touch a lockfile, run a package manager, or tidy up stray files; if something in the repo state
> blocks you, stop and report it as `RESULT: BLOCKED <reason>` instead of fixing it. Do NOT
> `git add`/`commit`/`push` — leave every
> change uncommitted in the working tree for the orchestrator's independent review. Add or extend
> only the tests explicitly requested under `Required evidence`. If you write tests, **run those
> tests once**. The Orchestrator runs the applicable evidence checks and owns the independent review.
>
> **Running your tests in the sandbox (WS-GOV-110, measured).** Workspace gate suites: `python -I -B <test file>`.
> Never redirect a cache to make a tool work and never start a database or Docker. A test run that cannot
> work in the sandbox is NOT a blocker: when the code is complete and only the run is missing, end
> `RESULT: DONE` and add the line `TESTS NOT RUN: <reason>` (known reasons: needs PostgreSQL/Docker/WSL).
> Use `RESULT: BLOCKED` only when the code itself cannot be completed.
>
> **Files.** Read a file over ~400 lines by locating with `Grep -n` and reading only the needed
> range — never the whole file, never the same range twice without a change in between. Write new code
> into cohesive modules named by behaviour: a new source or test file stays under ~400 lines; code
> added to a file already over ~800 lines goes into a new module unless it is a small change to
> existing logic. Name test files by the behaviour they cover, never by the work-order ID.
>
> Narrate continuously: a `PLAN: <step1> | <step2> | …` line up front, then a single-line
> `PROGRESS: [<n>/<total>] <present-tense action>` before every relevant action (and `… done` on
> completion), spaced so no gap exceeds ~2 min, stdout unbuffered, plus exactly one final
> `RESULT: DONE|BLOCKED <reason>`.

## C. Orchestrator only

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

Authoritative review routing, ci-test proof and tag/pin order: WM-SEC-42 Part C. WM-SEC-42-T1 is carried by this stub's acceptance protocol (scope `restic-floor`).

## Gate record

Gate #1 for the Envelope is recorded in webapp-management/work-orders/WM-SEC-42.md (operator approval 2026-12-06, revision b7802e27 re-approval). This stub only points to it.

## Completion
