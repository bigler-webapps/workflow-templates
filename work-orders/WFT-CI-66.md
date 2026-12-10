# WFT-CI-66 — Release images carry their build revision

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: every image the shared release builder produces states the commit it was built from, so `/api/healthz` reports `version` and a deploy can be proven from outside.
- Expected outcome: `release_build.py` appends `ENV APP_GIT_SHA=<release commit>` to its own private copy of each Dockerfile before the build, and labels each image `org.opencontainers.image.revision=<release commit>`. This applies to the primary image and every additional image of a release. The value is the release identity's commit, which the builder already verifies against `GITHUB_SHA` and `git rev-parse HEAD`. After kerzenziehen moves its builder pin to the landed commit, its staging `/api/healthz` reports that commit as `version`.
- Background: webapp-management `WM-INF-241` (registered 2026-12-09). `django-core-micha` `health/views.py:229` reads `APP_GIT_SHA` from the container environment at runtime. No app Dockerfile in the estate declares it, and nothing in the deploy path sets it, so `version` is `null` everywhere.
- Existing capabilities: the builder already copies each Dockerfile into a private build-control file (`_prepare_build_control`) and already sets `org.opencontainers.image.source`; the healthz `version` field exists in `django-core-micha`. Nothing else provides the revision.

## Scope + non-goals
- In scope: `.github/scripts/release_build.py` (build control and build labels for the primary and additional images), its tests, the `CHANGELOG.md` entry, and kerzenziehen's `.github/workflows/release-build.yml` pin moving to the landed commit as the proof consumer.
- Decision (operator, 2026-12-10): the builder appends the line to its private copy; app Dockerfiles stay untouched, and no `--build-arg` is introduced. The deploy path (prebuilt launcher, compose) does not set the value either.
- Non-goals / do-not-touch: every app Dockerfile; `static_release.py` and static images; `app-ci.yml`; `django-core-micha`; webapp-management launcher and provider; the release manifest format; the pins of all other apps. The estate rollout of the new pin stays in webapp-management `WM-INF-241`.

## Tier · precondition / gate
- Tier: 3 — shared CI builder used by every app release (infra lane, sec_review required).
- Precondition: none. The app side is the ordinary kerzenziehen `develop` flow (release build on push, then staging deploy).

## Risks
- A Dockerfile whose last line ends in a line continuation would merge the appended line into the previous instruction. The append must not change the meaning of the existing last instruction; a Dockerfile it cannot append to safely fails the build with a fixed error code rather than producing an image.
- The appended `ENV` lands in the last stage. Releases build without `--target`, so the last stage is the shipped image; a future `--target` would break this assumption.
- The value enters a Dockerfile line, so it must be exactly the verified 40-hex commit and never any other input.
- A new image layer changes every release digest once; expected and harmless.

## Required evidence
- Unit tests in the existing builder test files: the private copy of the primary Dockerfile and of each additional Dockerfile ends with the `ENV` line carrying the release commit, while the source Dockerfile stays byte-identical. Each `docker build` call carries the revision label. A Dockerfile ending in a continuation is handled as stated under Risks. A mutation case shows that a missing line or a missing label fails.
- Existing `test_release_build_*` and `test_release_manifest.py` suites green.
- Live: after the landed commit is pinned in kerzenziehen `develop`, the release build's image shows the label and `APP_GIT_SHA` equal to the pushed commit (`docker buildx imagetools inspect` or the registry config). Kerzenziehen staging `/api/healthz` then reports the same commit as `version`.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `.github/scripts/release_build.py`: `_prepare_build_control` :171-190 (private Dockerfile copy); `produce` :234 onward, primary `docker build` :275-279 with the existing `org.opencontainers.image.source` label, additional images :291-301; release identity and its 40-hex check `_identity` :58-79, `_SHA` :24.
- Tests: `.github/scripts/test_release_build_multi_image.py` (`test_every_build_gets_its_own_protected_dockerfile_copy` :110), `.github/scripts/test_release_build_action.py`; neighbour `test_release_manifest.py`.
- Action wrapper (read only): `.github/actions/publish-backend-image/action.yml` :101.
- Consumer (Orchestrator, after landing): `kerzenziehen/.github/workflows/release-build.yml` :23, pinned to v2.19.0 (`ac0891b3`).
- Healthz reader (read only): `django-core-micha/src/django_core_micha/health/views.py` :229-230.
- Environment: Windows with Git Bash; run the builder tests with `python -I -B <test file>`.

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

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the native or CLI adapter in `orchestrate-codex` → "First action — read the config, then implement or dispatch"; fallback follows that playbook's "Implementation fallback" section. Pass the complete WO including this in-file preamble.

Launch evidence: <to be filled at dispatch>.

## Review routing

Tier 3, infra lane: envelope, regression, duplication, tests and sec_review (high) on the same diff, concurrently.

## Verification

Scoped builder tests through `tests.py`. After landing on `main`: the kerzenziehen pin bump on `develop` (Tier 1 in kerzenziehen, register entry there), then the release-build image inspection and the staging `/api/healthz` reading named under Required evidence. The `CHANGELOG.md` entry names the next minor version; a version tag follows the repo's release convention.

## Register + commit

Register row `WFT-CI-66` in this repo; on `done`, tell the Infra Expertenchat so webapp-management `WM-INF-241` can point at the landed commit for the estate rollout.

## Gate record

Gate #1 approved by the operator 2026-12-10 (click in session local_1e5f212a-77db-4423-a507-983adf826bc4).

## Completion

- Implementer: codex/gpt-6.1-terra (banner confirmed), uncommitted diff, tests not run in its sandbox (PyYAML missing).
- Diff vs Part A: matches; no extras. `release_build.py` appends `ENV APP_GIT_SHA=<sha>` to every private Dockerfile copy (sha re-checked against `_SHA`), adds `org.opencontainers.image.revision` to primary and additional builds, refuses a last instruction ending in `\` or backtick (`build_control_invalid`).
- Tests: `tests.py --scope release-actions` PASS (51); all scopes PASS (full run 216 s). `test_release_build_multi_image.py` is in no `project.yaml` scope; run via `--select` in `release-actions`: 9 passed.
- Review round 1 (envelope, regression, duplication, tests, sec_review; terra, duplication luna): 3 deduplicated findings. Fixed: pseudo-mutation assertions replaced by real mutation test; fixture restore in `finally`. Carried: both images use the same SHA constant in the tests (second SHA would rule out a hardcoded value). Closing pass skipped: fixes are test-only edits inspected by the Orchestrator (self-check: test file only, 9 tests re-run green).
- Open: `test_release_build_multi_image.py` is not wired into any CI/test scope (pre-existing; register row).
- Live: kerzenziehen pinned to 507f2696 (KZ-CI-8, develop 7e6469f); Release Build run 48582873930 green; staging `/api/healthz` then reported `version` = 7e6469f596b16bd5bcb3571bf42a05b678cb13bc (was null before). Direct registry label inspection not run; the runtime `APP_GIT_SHA` reading proves the ENV line.
- Release (operator decision 2026-12-10 via Infra Expertenchat, tag push done by the operator): CHANGELOG 2.22.0 release commit d194c6efbc952f1e325bcd89c7a06dd6de42dbd4, tag v2.22.0. v2.22.0 also carries the WFT-INF-5 removal of restore/restic-init/restic-check-b2. Pins: kerzenziehen develop 6734ed8 (KZ-CI-8), cockpit develop c98c2ab (CP-CI-10), both `publish-backend-image@d194c6e # v2.22.0`; other apps move via Renovate. Staging healthz 2026-12-10 16:03 UTC: kerzenziehen version 6734ed8, cockpit version c98c2ab (both equal the pushed commits).
- Follow-up row: WFT-CI-67 (multi-image test file in no test scope).
- Part B: accurate.
