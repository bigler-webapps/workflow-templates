# WM-SEC-78 — Promtail role: extra redaction expressions through a variable

WO-Format: 2

# A. Envelope

## Goal & expected outcome
- Part of `webapp-management` WM-SEC-78 (the leading work order). This file covers only the shared role.
- A consumer adds link shapes whose URL carries a credential with a setting, without a new version of the role.
  1. Role variable `promtail_redact_extra_expressions` (default: empty list); one `replace` stage per entry, after the
     four built-in stages, only when `promtail_redact_secrets` is true.
  2. A host without its own list renders exactly the four built-in stages.
  3. Only the secret part of a line is replaced; the rest of the line stays readable; harmless lines stay unchanged.

## Scope + non-goals
- In scope: the `promtail` role (template, defaults, tests), its test scope and the changelog.
- Carried: none
- Non-goals: no list of a consumer in the role or its defaults; no change of the Promtail version or of other roles.

## Tier · precondition / gate
- Tier: 3 (data exposure).

## Required evidence
- T1: the role tests (scope `promtail-role`): sample lines per shape, plain and as JSON with `\u0026`, lose only the
  secret part; without an own list the role renders the four built-in stages. Sample values are invented.

---

# B. Implementation map

## B. Implementation map

- `ansible/roles/promtail/` (`templates/promtail-config.yml.j2`, `defaults/main.yml`, `tests/`), `CHANGELOG.md`, `project.yaml`.

---

# C. Orchestrator only

## Gate record

Gate #1 approved by the operator 2026-12-25 (recorded in `webapp-management` WM-SEC-78).

## Completion
