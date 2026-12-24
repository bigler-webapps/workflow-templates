# WFT-CI-68 — Remove the five unused hosted-job actions, two small CI repairs

Extended by the Infra Expertenchat on 2026-12-24: absorbs WFT-CI-67 (a test file no scope runs), CI-22 (a pin on a tag object) and WFT-CI-60 (a changelog note about `deploy-traefik`, which goes away here). webapp-management `WM-INF-248` was merged into this row on 2026-12-20.

## A. Envelope

### Goal and outcome

- Goal: remove the composite actions `janitor`, `deploy-traefik`, `sync-kuma-notifications`, `restic-check-local` and `backup` from `main` of workflow-templates, together with the tests and docs that exist only for them.
- Why: WM-INF-227, WM-INF-230 and WM-INF-234 moved these jobs host-local. No estate repository calls them on `main` any more. Dead actions keep a supply surface, tests and docs alive for nothing.
- Expected outcome: the five action folders are gone, every remaining test passes, README and CHANGELOG no longer offer them, and no other action changes behaviour.
- Two small repairs in the same files' neighbourhood:
  - `test_release_build_multi_image.py` runs in a test scope, so gate runs see it. Today no scope of `project.yaml` names it.
  - `app-ci.yml` pins `pnpm/action-setup` to a commit with a true version comment. Today the pin is the object of the moving tag `v4`, and the comment says v4.4.0 while the code that runs is v4.3.0.
- Existing capabilities: none to build. Existing tags (for example `v2.13.0`, `v2.21.0`) keep the actions; tags are never moved or deleted.

### Scope and exclusions

- In scope:
  - the five folders under `.github/actions/`;
  - tests that exist only for them: `test_janitor_action.py`, `test_backup_action.py`, `test_restic_check_actions.py`, `test_deploy_traefik_allowlist.py`, `scripts/tests/test_sync_kuma_notifications_action.py`;
  - the parts of shared tests that cover them: the `deploy-traefik` cases in `test_deploy_app_action.py`, the `backup` and `restic-check-local` entries in `test_no_restic_secrets_in_actions.py`;
  - README sections and a CHANGELOG entry (under Unreleased; no new tag);
  - `project.yaml`: `test_release_build_multi_image.py` joins the scope `release-actions`;
  - `app-ci.yml`, the one `uses:` line of `pnpm/action-setup`: commit `b906affcce14559ad1aafd4ab0e942779e9f58b1`, comment `# v4.3.0`. This is the code that runs today, so nothing changes for the apps. `test_pnpm_action_setup_dest.py` follows with the version it expects.
- Retired-guard: where a shared test keeps an assertion that a retired action stays absent (as `test_the_b2_check_action_is_retired` does), add the same absence assertion for the five removed actions.
- Excluded:
  - `scripts/kuma_sync.py` and its tests: `register-kuma-monitors` still uses it;
  - every other action, every workflow, and everything in `app-ci.yml` except that one `uses:` line; no newer version of `pnpm/action-setup`;
  - webapp-management-template: it calls four of the actions by tag and keeps working; its own cleanup is not part of this WO;
  - any tag, release or ref operation;
  - archived work-order files and old WOs that mention the actions.
- If a remaining action, workflow or script turns out to call one of the five, stop and report it. That is a scope change.

### Tier

- Tier 3: CI (shared workflow-templates repository, infra lane). Removal and a pin of the same code, no new logic. Effort 2/10.

### Risks

- A hidden caller: an estate repository that still references `@main` of one of the actions would break. The Expertenchat checked on 2026-12-11 that only webapp-management-template refers to them, and only by tag. The Orchestrator repeats that check before landing. Repeated on 2026-12-24 over all local repositories, `main` and `develop`: no caller found.
- A shared test losing a guard it still needs for the remaining actions. Only the cases for removed actions go.

### Required tests to write

- The absence assertion for the five removed actions (see Retired-guard), in `test_no_restic_secrets_in_actions.py`, whose scope runs in the gate.
- No other new test. The remaining suites must stay green.

### Carried findings

- Carried: none

## B. Implementation map

- Actions to remove: `.github/actions/{janitor,deploy-traefik,sync-kuma-notifications,restic-check-local,backup}/action.yml`.
- Whole-file tests to remove: `.github/scripts/test_janitor_action.py`, `.github/scripts/test_backup_action.py`, `.github/scripts/test_restic_check_actions.py` (its B2-retired guard at :35-36 moves to the shared absence test), `.github/scripts/test_deploy_traefik_allowlist.py`, `scripts/tests/test_sync_kuma_notifications_action.py`.
- Shared tests to trim: `.github/scripts/test_deploy_app_action.py:151` (action table entry) and `:284-291` (two deploy-traefik tests); `.github/scripts/test_no_restic_secrets_in_actions.py:4`, `:24-28`, `:93-106` (entries and mutation cases for backup and restic-check-local).
- Keep: `scripts/kuma_sync.py`, `scripts/tests/test_kuma_sync.py`, `scripts/tests/test_kuma_monitor_policy.py`, `.github/actions/register-kuma-monitors/`.
- Docs: `README.md:34-36` (table rows), `CHANGELOG.md` (Unreleased entry).
- Test scope: `project.yaml`, entry `release-actions`. Pin: `.github/workflows/app-ci.yml:828`; its test: `.github/scripts/test_pnpm_action_setup_dest.py:23` and `:83`.
- Environment: the working tree carries foreign uncommitted changes in `.github/scripts/prebuilt_static_target.py` and its test; do not touch them.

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
> **Running your tests in the sandbox (WS-GOV-110, measured).** Django-core / Django app pytest: use the
> repo's own interpreter, `<repo>\.venv-test\Scripts\python.exe -m pytest -p no:cacheprovider <file>`; the bare
> `python` has no `django_core_micha`. Vitest works only when your writable root is that repo
> (`node node_modules/vitest/vitest.mjs run <file>`; with another root it fails with EPERM on
> `node_modules\.vite-temp`). Workspace gate suites: `python -I -B <test file>`. Never redirect a cache to
> make a tool work and never start a database or Docker. A test run that cannot work in the sandbox is NOT
> a blocker: when the code is complete and only the run is missing, end `RESULT: DONE` and add the line
> `TESTS NOT RUN: <reason>` (known reasons: needs PostgreSQL/Docker/WSL; SWC native addon refuses any
> sandbox cache folder, so Vitest on an SWC-plugin frontend such as jg-ferien cannot start). Use
> `RESULT: BLOCKED` only when the code itself cannot be completed.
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

- Infra lane, Tier 3: configured implementer writes the removal; independent review with envelope, regression, duplication, tests and sec_review lenses; the Orchestrator lands on `main`.
- Before landing, repeat the caller check over the whole workspace (all repos except workflow-templates and the `.claude/scratch` snapshots): no `@main` or `@<branch>` reference to the five actions may remain.
- Tests: the workflow-templates scopes affected by the removal, through `tests.py`; the changed `uses:` line in `app-ci.yml` is proven by one app CI run on a `ci-test/WFT-CI-68` ref (frontend job green), since app callers pin a tag and do not see `main`. Run `test_pnpm_action_setup_dest.py` and `test_deploy_app_action.py` by `--select`.
- Push to workflow-templates `main` needs SLOT/GO/END from the Infra Expertenchat. No tag.
- On landing: set WFT-CI-68 to `done` with the landing SHA and review line; report to the Infra Expertenchat.
- Report back to: local_352c82ad-06db-4503-bbca-a5a9c223d20c (Infra Expertenchat).

## Gate record
Gate #1 approved by the operator 2026-12-11 (click in session local_1e5f212a-77db-4423-a507-983adf826bc4, "Beide freigeben"); handover to a laptop Orchestrator session. That approval covers the removal of the five actions only; the extension of 2026-12-24 needs its own.

Gate #1 for the extended scope approved by the operator 2026-12-24 ("Freigeben, starten", Infra Expertenchat, session local_352c82ad-06db-4503-bbca-a5a9c223d20c).

## Completion
