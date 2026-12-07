# WFT-INF-5 — Retire the restic and restore composite actions (pointer stub for WM-INF-234)

## A. Envelope

### Goal and expected outcome

Pointer stub. The authoritative Envelope is `webapp-management/work-orders/WM-INF-234.md` (Gate #1 recorded there, webapp-management@e3e7c148, requirement 5); this stub restates only the workflow-templates deliverables. Target repository: `workflow-templates` (`main`). Tier 3, infrastructure lane (backup and restore credentials).

After this WO the composite actions `restore`, `restore-source-export`, `restore-dest-import`, `restic-init` and `restic-check-b2` under `.github/actions/` no longer exist, and no workflow or action in this repository references `RESTIC_` or `B2_` secrets (the restic and B2 consumers run on ops, not in GitHub).

### Scope and non-goals

In scope: delete the five composite actions and the tests that exist only for them (or reduce those tests to what remains), and add a guard test that fails when any workflow or composite action under `.github/` references a `RESTIC_` or `B2_` secret or input name. A release tag (Orchestrator) and the callers' pin bump (Orchestrator, in webapp-management and webapp-management-template) follow.

Not in scope: the `backup` and `restic-check-local` composites (named by WM-INF-227 and WM-SEC-42, not by WM-INF-234 requirement 5; if they still read `RESTIC_` or `B2_` names when this WO starts, the guard test lists them as a named, dated exception owned by those WOs), backup schedule, retention, any other composite logic.

### Tier, precondition

Tier 3. Starts only after the webapp-management side has removed every caller of the five actions (WM-INF-234 requirements 3 and 5, after the R3 evidence and the restore proof on ops). Landing earlier breaks a caller.

### Required evidence

One guard test file, named by behaviour, in an existing scope of `project.yaml`: it fails on a synthetic action that names `RESTIC_REPO_B2` or `B2_KEY_ID`, and passes on the tree after the deletion. Existing action tests stay green.

## B. Implementation map

- Actions to delete: `.github/actions/restore/`, `.github/actions/restore-source-export/`, `.github/actions/restore-dest-import/`, `.github/actions/restic-init/`, `.github/actions/restic-check-b2/`.
- Tests referencing them: `.github/scripts/test_restic_check_actions.py` (loads `restic-check-b2`, keep the local-action part), plus any restic-floor test that loads a deleted action (search by the action names).
- New guard test: one file under `.github/scripts/`, added to the matching `project.yaml` test scope.
- Do not edit callers, tags or README versions; the Orchestrator owns release and pins.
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

## C. Orchestrator only

> Not addressed to the implementer.

Dispatch only after the precondition holds. Review per Tier 3 infra lane. Release tag and pin bumps by the Orchestrator.

## Gate record

Gate #1 approved by the operator 2026-12-07 as requirement 5 of WM-INF-234 (webapp-management@e3e7c148); this pointer stub created by the Orchestrator of WM-INF-234 as that Envelope requires.

## Completion
