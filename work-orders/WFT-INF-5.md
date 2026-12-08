# WFT-INF-5 — Retire the restic and restore composite actions (pointer stub for WM-INF-234)

## A. Envelope

### Goal and expected outcome

Pointer stub. The authoritative Envelope is `webapp-management/work-orders/WM-INF-234.md` (Gate #1 recorded there, webapp-management@e3e7c148, requirement 5); this stub restates only the workflow-templates deliverables. Target repository: `workflow-templates` (`main`). Tier 3, infrastructure lane (backup and restore credentials).

After this WO the composite actions `restore`, `restore-source-export`, `restore-dest-import`, `restic-init` and `restic-check-b2` under `.github/actions/` no longer exist, and no workflow or action in this repository references `RESTIC_` or `B2_` secrets (the restic and B2 consumers run on ops, not in GitHub).

### Scope and non-goals

In scope: delete the reusable workflow `.github/workflows/restore-cross-server.yml` (WM-INF-234 requirement 4: deleted without replacement; its only consumers are two of the five actions, so it cannot stay), delete the five composite actions and the tests that exist only for them (or reduce those tests to what remains), and add a guard test that fails when any workflow or composite action under `.github/` references a `RESTIC_` or `B2_` secret or input name. A release tag (Orchestrator) and the callers' pin bump (Orchestrator, in webapp-management and webapp-management-template) follow.

Not in scope: the `backup` and `restic-check-local` composites (named by WM-INF-227 and WM-SEC-42, not by WM-INF-234 requirement 5; if they still read `RESTIC_` or `B2_` names when this WO starts, the guard test lists them as a named, dated exception owned by those WOs), backup schedule, retention, any other composite logic.

### Tier, precondition

Tier 3. Starts only after the webapp-management side has removed every caller of the five actions (WM-INF-234 requirements 3 and 5, after the R3 evidence and the restore proof on ops). Landing earlier breaks a caller.

### Required evidence

One guard test file, named by behaviour, in an existing scope of `project.yaml`: it fails on a synthetic action that names `RESTIC_REPO_B2` or `B2_KEY_ID`, and passes on the tree after the deletion. Existing action tests stay green.

## B. Implementation map

- Actions to delete: `.github/actions/restore/`, `.github/actions/restore-source-export/`, `.github/actions/restore-dest-import/`, `.github/actions/restic-init/`, `.github/actions/restic-check-b2/`. Also delete the reusable workflow `.github/workflows/restore-cross-server.yml`: it is the only consumer of source-export and dest-import, no replacement (WM-INF-234 Envelope).
- Tests: delete `test_restore_source_export.py`; edit `test_restic_check_actions.py` (keep the local-action part), `test_restic_floor_actions.py` (drop the `restic-check-b2` case), `test_restic_ssh_credential_transport.py` (drop restic-init, restore-source-export, restic-check-b2, restore-dest-import), `test_stack_recovery_callers.py` (restore and restore-dest-import reads near line 257), `test_tailnet_job_args.py` (expected set loses `restore-dest-import` and `restore`).
- Keep `backup` and `restic-check-local` (WM-INF-227 and WM-SEC-42); the guard names them as the only exceptions.
- Docs: `README.md` row `actions/restore` and line 66; add a CHANGELOG entry; no version or pin edits.
- New guard test: one file under `.github/scripts/`, added to the matching `project.yaml` test scope (the restic scope at line 7).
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

- Implementer codex/gpt-6.1-terra (medium) ended BLOCKED with no changes: a workspace hook rejected its edit script. The Orchestrator wrote the change directly (fallback), reviewed independently.
- Built: five composite actions and `restore-cross-server.yml` deleted, `test_restore_source_export.py` deleted, four tests reduced to what remains, README row and line, CHANGELOG entry under Unreleased, new guard `test_no_restic_secrets_in_actions.py` in the `restic-floor` scope. The guard pins the exact credential names of the two exceptions (`backup`, `restic-check-local`, owners WM-INF-227 and WM-SEC-42) and fails on a new name, a gone file or a pinned name no longer used; it reads full names only, so deploy-app's `B2_`/`RESTIC_` env scrub filter is not a credential read.
- Review rounds 1 and 2 (infra lane, five lenses). Round 1: envelope blocker (the workflow deletion is not in Part A) rejected, WM-INF-234 requirement 4 already says it is deleted without replacement, Part A now states it; accepted and fixed: exceptions pinned to exact names, guard tested against synthetic files outside the exceptions. Round 2: envelope defect (a no-install test goes beyond the credential guard) fixed by keeping the original floor-guard intent, tests defect (inventory could shrink unnoticed) fixed by asserting both folders and both exceptions. regression, duplication, sec_review: no findings in either round.
- Tests: `restic-floor` 12 green after the last fix; the other six scopes green on the tree before the last two test-only edits (app-ci-e2e 113, release-actions 51, prebuilt-target 258, base-role 13, runner-roles 223, staging-health 24).
- Part B: errors: it missed the reusable workflow `restore-cross-server.yml`, the tests `test_restic_floor_actions.py`, `test_stack_recovery_callers.py` and `test_tailnet_job_args.py`, and that no restic installer remains for the floor test; found by the Orchestrator while mapping.
- Release (Infra decision 2026-12-08): no tag and no pin bump now. Nothing calls the removed composites any more, so a tag changes nothing for a caller and a bump would only cost CI. The removals ship with the next workflow-templates release, at the latest the one that carries WM-INF-227's check-local removal.
