# WM-SEC-84 — the log store refuses delete requests, Promtail takes a memory limit per host: the two shared roles

WO-Format: 2

# A. Envelope

## Goal & expected outcome
- Part of `webapp-management` WM-SEC-84 (the leading work order, Gate #1 recorded there). This file covers the roles
  `ansible/roles/loki` and `ansible/roles/promtail` in this repository.
- Findings (2026-12-30): Loki on `monitoring` has no login and its delete interface is open, because `deletion_mode` is not
  set (S537). Promtail on `staging` works at its fixed memory limit of 128 MiB.
- Expected outcome:
  1. Loki refuses a delete request. Reading, writing and the retention work as before. The setting takes effect on the
     running store with the next run of the role.
  2. The memory limit of Promtail can be set per host. Every host that sets nothing keeps 128 MiB.

## Scope + non-goals
- In scope: the roles `loki` and `promtail`, their tests, the test scope for the `loki` role and the changelog.
- Carried: none
- Non-goals: a login or a proxy in front of Loki; false log lines from a server that is allowed to write; the replacement
  of Promtail; its repeated message about containers it cannot read; Loki or Grafana version changes.

## Tier · precondition / gate
- Tier: 3 (the leading work order).

## Risks
- The retention must stay independent of the delete mode; this is proven on the pinned Loki version.
- Loki restarts when its configuration changes; the shippers send the missing seconds afterwards.

## Required evidence
- WM-SEC-84-T3: role `loki`: the rendered configuration refuses deletion and keeps the retention; a run of the pinned Loki
  version with invented lines in a throwaway container shows that a delete request is refused and that the retention still
  marks old data. Role `promtail`: the default limit is unchanged, a value for a host is rendered.

---

# B. Implementation map

- `ansible/roles/loki/templates/loki-config.yml.j2` (`limits_config`, compactor), `templates/docker-compose.yml.j2`
  (single-file bind mount of the configuration), `defaults/main.yml`, `tests/test_loki_memory_and_wal.py`.
- `ansible/roles/promtail/templates/docker-compose.yml.j2` (fixed `mem_limit`, config checksum label), `defaults/main.yml`,
  `tests/`.
- `project.yaml` (`tests:`, scope `promtail-role` exists, none for `loki`), `CHANGELOG.md`.

---

# C. Orchestrator only

## Gate record

Gate #1 approved by the operator 2026-12-31 (recorded in `webapp-management` WM-SEC-84, webapp-management@bb520211).

## Completion
