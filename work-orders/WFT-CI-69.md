# WFT-CI-69 — README for the infrastructure architecture document (pointer)

Pointer to `webapp-management/work-orders/WM-INF-279.md` (private repository), which holds the single Envelope, Part B and Part C.

Deliverable in this repository: `README.md` rewritten to list the reusable workflows and composite actions that exist today, the tag-pinning contract and the repository's role, and to point to the architecture document. This repository is public: the README names no internal host, tailnet tag, port, IP address, account name or credential location. Tier 1, tests: none.

## Gate record

## Completion

Tier 1 · tests: none · self-check: `README.md` rewritten for the present role (reusable workflows, actions, Ansible collection, release contract), tag pinning and the commit pin of the collection, contents table, legacy actions named as kept for pinned callers; the old inventory-resolver requirements and scripts section are gone; its 5 relative links resolve; no internal host, tag, port, IP or credential-location text (pattern check and reading). Sources still contain tailnet DNS-name strings (finding 10 in `webapp-management/work-orders/WM-INF-279.md`, not in scope). Part B: accurate. Foreign open paths: `.github/scripts/prebuilt_static_target.py`, `.github/scripts/test_prebuilt_static_target.py` (another session's work order).
