# Carried findings

Accepted review findings that a WO deliberately did not fix (`orchestrate-codex` → "Record the disposition"). One line per finding; no register row and no WO of its own. The operator decides when collected items are built; a finding that causes observed harm becomes a regular defect WO. Remove a line when it is resolved.

| Date | Source WO | File | Finding | Severity |
|---|---|---|---|---|
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/templates/gh-runner@.service.j2 | /proc is not hidden between slots (no hidepid); separate UIDs are the only boundary, as documented in the README. | defect |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/tasks/ci.yml | Slots 1 to 4 share one CI caller key (issuer binds caller to slot class, not slot); a compromised slot can sign as another CI slot. | defect |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/tasks/ci.yml | The NodeSource and Docker apt keyrings are fetched without a pinned fingerprint. Unchanged from before this WO. | defect |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/tasks/slot-runner.yml | If the move of the staged runner tree fails after the previous slot tree was moved away, the slot has no directory until the apply is rerun (idempotent rerun recovers). | nit |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/tests/test_gh_runner_slot_isolation.py | The byte-identity test for defaults-off covers four templates only; check-mode skips, the archive prune and the slot-start tasks have no behavioural test beyond their conditions. | defect |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/tasks/slot-prereq.yml | The AppArmor profile lets any local user run /usr/bin/rootlesskit with a user namespace (documented; /etc/apparmor.d/local override is root-controlled). | nit |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/tasks/ci.yml | The archive prune runs only while isolation is on; after a rollback the archived job checkouts are not pruned until isolation is re-enabled. | nit |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/files/gh-runner-docker.service | LimitNPROC=infinity gives no per-slot fork limit; one slot can exhaust process slots for the others. | defect |
| 2026-12-22 | WFT-CI-74 | .github/workflows/app-ci.yml | In the security job's audit step the pip-audit dependency tree (not hash-pinned) runs after the image build in the same step; on Linux it can read HRAM_ENGINE_READ_TOKEN from the step process environment. Splitting build and audit into two steps closes it. | defect |
| 2026-12-22 | WFT-CI-74 | .github/scripts/test_app_ci_pip_audit_step.py | No test asserts that no `docker run`, `create` or `tag` goes through `subprocess.run`. | defect |
| 2026-12-22 | WFT-CI-74 | .github/scripts/test_app_ci_pip_audit_step.py | A tar error after valid members (and with it the drain of the docker pipe) is not exercised. | defect |
| 2026-12-22 | WFT-CI-74 | .github/scripts/test_app_ci_pip_audit_step.py | The fail-closed paths for an unreadable `direct_url.json` have no test. | defect |
| 2026-12-22 | WFT-CI-74 | .github/scripts/test_app_ci_pip_audit_step.py | The secret test never emits docker output and leaves the stream and install failure paths out. | defect |
| 2026-12-22 | WFT-CI-74 | .github/scripts/test_app_ci_pip_audit_step.py | `printable()` for directory names has no test. | nit |
| 2026-12-22 | WFT-CI-74 | .github/scripts/test_app_ci_security_gates.py | The env assertions of the audit step are substring matches, not a parsed `env:` mapping. | nit |
| 2026-12-22 | WFT-CI-74 | .github/scripts/test_app_ci_pip_audit_step.py | No negative case shows that a requirement with extras that is missing from the image fails. | nit |
| 2026-12-22 | WFT-CI-74 | .github/workflows/app-ci.yml | `tarfile` keeps every member of the streamed image, so memory grows with the image's file count. | nit |
| 2026-12-22 | WFT-CI-74 | .github/workflows/app-ci.yml | The audit build has no `--pull`; a cached base image or install layer on a self-hosted runner decides the audited versions. | nit |
| 2026-12-22 | WFT-CI-74 | .github/workflows/app-ci.yml | The requirement cross-check does not follow `-r` includes. | nit |
| 2026-12-22 | WFT-CI-74 | .github/workflows/app-ci.yml | Without `backend/requirements.txt`, a mistyped `dockerfile` input ends with a notice and exit 0. | nit |
| 2026-12-22 | WFT-CI-76 | .github/scripts/release_build.py | If a process holds the push pipe open after the push exits, the reader thread outlives `_run` and can refill the cleared tail buffer (memory only, never reported). | nit |
| 2026-12-22 | WFT-CI-76 | .github/scripts/test_release_build_action.py | The file is past the size guideline; `PushFailureClassTests` can move to its own module once the `release-actions` scope and the acceptance select name it. | nit |
| 2026-12-22 | WFT-CI-76 | .github/scripts/test_release_build_action.py | No case pins that a last error line longer than the 8 KiB tail keeps the exit code, and the two held-pipe tests depend on the reader consuming within 1 s. | nit |
| 2026-12-24 | WFT-CI-68 | .github/scripts/private_origin_keys.py | No action or workflow calls the helper any more; only an environment-gated proof in webapp-management loads it by hash. Retire helper, test and doc together, or give it a caller. | nit |
| 2026-12-24 | WFT-CI-68 | .github/actions/register-kuma-monitors/action.yml | Text still names removed actions, here and in tailnet-connect/action.yml, scripts/kuma_sync.py and the helper's docstring. | nit |
| 2026-12-29 | WM-INF-291 | .github/scripts/prebuilt_release_compose.py | The version proof for a new foreign digest does not recognise short pre-release markers (`-a1`, `-b1`, `-m1`, `-ea.1`, `-next`) of the same numeric version and admits such a digest without an approval. | defect |
| 2026-12-30 | WFT-CI-70 | .github/scripts/test_publish_backend_image.py | The guard against a direct publish in app-ci.yml looks for three literal strings; `docker image push`, `docker buildx build --push` or doubled blanks pass it. The strings are older than this order. | nit |
| 2026-12-31 | WM-SEC-83 | ansible/roles/github_runner/files/reset-production.py | A FUSE mount of another account in a shared temporary directory (without `allow_root`) makes root's `stat` fail, so the production slot stays offline while that mount exists. | defect |
| 2026-12-31 | WM-SEC-83 | ansible/roles/github_runner/files/reset-production.py | The kernel persistent keyring of the slot's uid is not cleared; a job can leave data there for the next one, nothing executes it. | nit |

## Resolved

| Resolved | Key | Source WO | Resolved by | Finding |
| --- | --- | --- | --- | --- |
| 2026-12-30 | 658d036c | WFT-CI-68 | WFT-CI-70 | No test scope runs test_deploy_app_action.py, test_pnpm_action_setup_dest.py, test_private_origin_keys.py or test_tailnet_job_args.py; two of them held a red test unnoticed. |
