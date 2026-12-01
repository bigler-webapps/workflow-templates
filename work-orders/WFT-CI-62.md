# WFT-CI-62 — Approved host mounts for prebuilt targets

Pointer to the approved Tier 3 Envelope in `webapp-management/work-orders/WM-INF-171.md`. Its Gate #1 and scope govern this work.

## A. Envelope

Split from [WM-INF-170](WM-INF-170.md) (operator, 2026-11-27), within [WM-INF-90](WM-INF-90.md). WM-INF-90 Part A (goal, required tests, invariants) stays the authority for the cutover itself; this Envelope adds the one capability the strict prebuilt target lacks and moves hpc-bridge onto ops.

### Goal and outcome

The strict prebuilt target accepts named volumes only. hpc-bridge's backend needs one host data directory, written both by the backend and by the sciCORE agent's rsync data plane. After this work order an ops-deployed app may use a host directory only when it is listed on a reviewed per-app allowlist, and hpc-bridge is deployed by ops on staging and on research-prod like reimbursements. When done:
- the reviewed operations policy can carry, per app and environment, approved host mounts: service, absolute host source, container destination and mode (read-only or read-write); the SDK, the launcher and the provider refuse every host bind that is not on that list, and every listed one whose source is inside the ops-owned application directory, under a runtime or secret path, a symlink, or missing (the source is never created by Compose);
- the list holds exactly one entry per environment: hpc-bridge's data directory, read-write, for the backend service;
- the data directory lives outside the application directory at `/srv/data/hpc-bridge/<environment>`, provisioned by Ansible with owner and permissions that let both the backend container and the existing rsync account write, so the ownership cutover of the application directory does not take the rsync writer's access away;
- the existing data is moved to the new path by an Ansible step inside the cutover window, so nothing is lost and running or past results stay visible; any backup or staging-refresh inventory that names the old path follows the new path in the same change;
- hpc-bridge releases come from version tags on `develop`'s merge commit (not from `main`), built by `release-build.yml` (workflow-templates v2.19.0 or later); a tag release is deployed by ops like a branch release, and a tag on any other commit is refused;
- the legacy deploy in hpc-bridge's `main.yml` is disabled in the same change (staging) or the same promotion (production) that makes ops authoritative; there are never two active paths;
- the first ops deploy succeeds on staging and on research-prod (status `deployed`, health 200), production is eligible for break-glass, and the WM-INF-90 ledger row records staging, production and recovery evidence.

### Order

After WM-INF-170 wave 1 has put the research-prod launcher and provider live. Staging first, then research-prod with one Gate #3 promotion.

### Scope and exclusions

In scope: the approved-mount support in the SDK (workflow-templates), the launcher and provider roles and enrolment values (webapp-management), the target construction and the policy through its owner WM-SEC-17 (webapp-operations), hpc-bridge's workflows, compose, `project.yaml` and `secrets.yaml`, the data directory provisioning and move, the contract tests, the ledger.

Excluded: any other app's host mounts (cockpit's `topic-hints.json` is removed instead, under its own work order); static targets (WM-INF-172); hpc-bridge feature code and the sciCORE agent; changing the rsync account or its SSH access; deleting the old data directory (operator step after acceptance).

### Risks

- An approved host mount is a hole in the strict target; a broad or symlinked source could expose host files to a container. The list is per app and environment, exact, and checked at every layer.
- The data move runs while sciCORE jobs may deliver results; the move happens inside the cutover window with the bridge flows quiet, and an interrupted move must leave the old directory intact.
- Between the research-prod ownership cutover and the promotion hpc-bridge has no production deploy path; the containers keep running (WM-INF-167 pattern: promotion prepared first).
- A wrong tag rule could let an unreviewed commit reach production.

**Tier 3** (production CI/CD, deploy target contract, shared CI templates).

### Required tests to write

As WM-INF-90 "Required tests to write" for hpc-bridge (no legacy deploy step after cutover; `develop` cannot target production; no double deploy at the switch; production authorization rejects direct pushes, bot promotions and a mismatched SHA before secrets; statuses refer to the exact source SHA). In addition:
- SDK, launcher and provider: an unlisted host bind is refused; a listed bind with a source inside the application directory, under a runtime or secret path, a symlink, missing, or with another mode or destination is refused; the listed bind renders exactly as approved; named volumes keep working;
- policy: an approved mount for one app or environment never applies to another;
- hpc-bridge: a tag on a non-develop commit is refused; a tag release deploys like a branch release;
- provisioning: the data directory's owner and permissions allow the backend and the rsync account to write; the move keeps every file and leaves the source intact on failure.

Operator decision 2026-11-29: production tag identifies the authorized human-approved develop-to-main merge SHA and that SHA is also on develop.

## B. Implementation map

- Target: workflow-templates, main. `.github/scripts/prebuilt_target.py`, `prebuilt_static_target.py` as reference, relevant tests, `.github/scripts/release_manifest.py`, `.github/scripts/release_build.py`, `.github/actions/publish-backend-image/action.yml`, their tests, and `docs/prebuilt-target-executor.md`. The parent map names release-build.yml, which is an app workflow; these are the actual shared release producer and identity files.
- `project.yaml`: declare the affected prebuilt-target test scope for the workspace test runner; WSL scopes require a whole-scope gate.
- Build on v2.20.0. Coordinate foreign changes in the shared documentation before editing it.
- Chunk 2026-12-01 (live defect, first production deploy): `prebuilt_target.py` `_validate_target` (line 205) and the deploy path (line 1058) compare `expected.ref` with `_ENVIRONMENTS[environment]`, so the hpc-bridge production tag identity `refs/tags/v0.20.1` fails `environment_ref_mismatch` (wrapped by the transport into `configuration_invalid`).
- Fix: one shared helper accepts for `production` ONLY a repository enrolled for tag releases (`bigler-webapps/hpc-bridge`) with a ref accepted by `release_manifest.valid_source_ref` AND starting with `refs/tags/`; every other repository/environment keeps the exact `_ENVIRONMENTS` ref, fail-closed. Use it at both places. Do not touch `prebuilt_static_target.py` (not on hpc-bridge's path; foreign uncommitted edits there).
- Tests in a new file `.github/scripts/test_prebuilt_target_tag_release.py` named by behaviour: hpc-bridge production accepts `refs/tags/v0.20.1` through `_validate_target` and the deploy-path check (reuse fixtures of `test_prebuilt_target.py`); refused: another repository with a tag ref, hpc-bridge staging with a tag ref, hpc-bridge production with `refs/heads/develop`, malformed tags (`refs/tags/v1.2`, `refs/tags/v01.2.3`, `refs/tags/v1.2.3-rc1`, `refs/tags/V1.2.3`, `refs/tags/v1.2.3/x`); `refs/heads/main` still passes for every production target.

## Preamble

> You are the dispatched implementer. Run `codex-hook-canary-ws-gov-60` as the first tool action.
> Continue on the expected denial. Otherwise report unverified coverage once and continue under the existing gates.
> Read WM-INF-171, WM-INF-90 Part A and their Gate records, the nearest governance and the relevant role skill.
> Edit only the files named in Part B for the repository you were assigned, and run only the new tests you wrote. Preserve parallel work.
> Do not access hosts or credentials, dispatch jobs or agents, run reviews, edit the register or write to git.
> Report progress and end with `RESULT: DONE` or `RESULT: BLOCKED` with the test evidence.

## C. Orchestrator only

> Implementer: stop here. The Orchestrator owns review, evidence, promotions, applies and landing.

## Gate record

Gate #1 approved by the operator 2026-11-27 in `webapp-management@9d7931ab`, as recorded in WM-INF-171.



## Completion (in progress)

Review: codex/gpt-6.1-terra and codex/gpt-6-luna; lenses envelope, regression, duplication, tests, sec_review. Round 1: two accepted test defects fixed; the envelope lens received only the pointer, so its scope verdict is not relied on. Closing round 2 used the full Envelope and raised two test defects, both fixed; no security blocker. Part B: parent release-build workflow mapping corrected to actual shared producer files. `tests.py` selected release action: 28 passed; approved-mount selection: 4 failed with `compose_parser_unavailable`, 3 passed. These are selections, not scope-gate evidence. WOPS-SEC-1 migration, shared SDK integration/pinning, CI proof and live cutover remain open. Foreign documentation hunks remain untouched.

Continuation: the existing, hash-pinned PyYAML 6.0.3 wheel was installed in the WSL Python user site; its SHA-256 matched the repository contract. `tests.py` complete scopes passed: release-actions 51/51 and the newly declared prebuilt-target scope 239/239. The additional `project.yaml` scope was necessary to obtain a whole-scope WSL gate and adds an unreviewed file after the previous closing round. A further review is warranted because that scope was added; no CI proof or live rollout is implied.

Round 3 (added `project.yaml` test scope): codex/gpt-6.1-terra envelope, regression, tests and sec_review; codex/gpt-6-luna duplication. One accepted test defect: rendered named volumes and binds shadowing the recovery gate lacked coverage. The finding was fixed in the test file; no blocker was raised. The corrected full prebuilt-target scope passed 240/240 via `tests.py`. The fix does not get an additional review round under the closing-pass rule. The producer candidate, CI proof and coordinated activation remain open.

2026-11-30: Operator explicitly authorized review round 4 for the selected candidate. The five lenses completed; the selected payload matched the repository diff. Envelope, regression, duplication and security raised no findings. The tests lens raised one carried defect: the host-directory replacement test invokes the snapshot check directly and does not prove the full deploy path rechecks it. The current deploy implementation calls the check; the untested integration remains open. Code commit 47fd1f7f28c7f5dd0da7f2c397b2973a5faec381 was verified byte-for-byte against the reviewed diff before commit. Part B: errors: the parent release-build workflow mapping was corrected to the shared producer files by the Orchestrator.

2026-12-01 chunk (live defect from the first hpc-bridge production deploy, WM-INF-171): the ops executor's transport refused the production tag identity `refs/tags/v0.20.1` with `configuration_invalid`, because `prebuilt_target.py` compared the release ref with `refs/heads/main` in `_validate_target` and in the deploy path (`environment_ref_mismatch`, wrapped by the transport). Fix: one helper `_release_ref_allowed` accepts, for production only, `bigler-webapps/hpc-bridge` with a ref `release_manifest.valid_source_ref` accepts and starting with `refs/tags/`; every other repository, staging and any other ref keeps the exact environment ref. New `test_prebuilt_target_tag_release.py` (valid tags by format, malformed tags, other repository, staging, develop ref, deploy-path check reached); `project.yaml` prebuilt-target scope extended. `tests.py` prebuilt-target scope 245 passed. Round 5 (all five lenses, selected patch): envelope raised that staging tag releases are refused (not accepted: the Envelope and the operator decision limit tag releases to production), tests lens raised a hardcoded-tag gap (accepted, fixed, no further round), regression, duplication and sec_review raised none. Part B: errors: the Part B map and the original tests never pushed a tag identity through the SDK target validation (found by the first live production deploy). `prebuilt_static_target.py` is not on hpc-bridge's path and was left alone (foreign edits there).

CI proof: hpc-bridge workflow_dispatch run 46470228454 on ci-test/WFT-CI-62 used caller b46254da498812ad6dc064fb3cc9964b7e872071 and downloaded/started the exact action at 47fd1f7f28c7f5dd0da7f2c397b2973a5faec381. It failed as expected with `release-build failed: source_ref_unsupported` before Docker or registry publication; this verifies the isolated negative case, not production-tag authorization or positive image publication. Complete local scopes: prebuilt-target 240 passed; release-actions 51 passed. The HPC test caller must never land on develop or main. SDK integration, production authorization, live cutover and staging/production evidence remain open.
