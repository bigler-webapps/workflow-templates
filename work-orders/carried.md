# Carried findings

Accepted review findings that a WO deliberately did not fix (`orchestrate-codex` → "Record the disposition"). One line per finding; no register row and no WO of its own. The operator decides when collected items are built; a finding that causes observed harm becomes a regular defect WO. Remove a line when it is resolved.

| Date | Source WO | File | Finding | Severity |
|---|---|---|---|---|
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/templates/gh-runner@.service.j2 | UMask=0077 on isolated slots can break job containers or tools running as a non-root user that share files with the runner user. Not observed; check at the item 7 and 8 runs. | nit |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/templates/gh-runner@.service.j2 | /proc is not hidden between slots (no hidepid); separate UIDs are the only boundary, as documented in the README. | defect |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/tasks/ci.yml | Slots 1 to 4 share one CI caller key (issuer binds caller to slot class, not slot); a compromised slot can sign as another CI slot. | defect |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/tasks/ci.yml | The NodeSource and Docker apt keyrings are fetched without a pinned fingerprint. Unchanged from before this WO. | defect |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/tasks/slot-runner.yml | If the move of the staged runner tree fails after the previous slot tree was moved away, the slot has no directory until the apply is rerun (idempotent rerun recovers). | nit |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/tests/test_gh_runner_slot_isolation.py | The byte-identity test for defaults-off covers four templates only; check-mode skips, the archive prune and the slot-start tasks have no behavioural test beyond their conditions. | defect |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/tasks/slot-prereq.yml | The AppArmor profile lets any local user run /usr/bin/rootlesskit with a user namespace (documented; /etc/apparmor.d/local override is root-controlled). | nit |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/tasks/ci.yml | The archive prune runs only while isolation is on; after a rollback the archived job checkouts are not pruned until isolation is re-enabled. | nit |
| 2026-12-15 | WFT-CI-71 | ansible/roles/github_runner/files/gh-runner-docker.service | LimitNPROC=infinity gives no per-slot fork limit; one slot can exhaust process slots for the others. | defect |
