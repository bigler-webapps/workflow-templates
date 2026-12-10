# WFT-INF-7 — deploy renders the in-stack scheduler set; remove the janitor action (workflow-templates side of webapp-management WM-INF-227)

Pointer stub. Feature, decisions, evidence and rollout: `webapp-management/work-orders/WM-INF-227.md`. This ID exists so this repo can carry its own review rounds and landing; it restates only this repo's deliverables.

# A. Envelope

- **Goal.** The scheduler sidecar of each app stack needs the app's declared command set at deploy time; the old hosted jobs lose their shared actions.
- **Outcome.** The deploy action renders the app's `infra.scheduled_commands` into the stack for the scheduler service, per environment. The `janitor` composite action is deleted (its last consumer, `janitor.yml`, is gone).
- **Scope.** Deploy rendering of the command set, tests, deletion of `.github/actions/janitor/`.
- **Exclusions.** No change to workflows other than this; no new secret; `tailnet-connect` stays for the manual workflows.
- **Tier.** 3 (shared deploy mechanics).
- **Tests to write.** The rendered set equals the declared list; an unsafe name is refused; staging and production each get their own set.
- **Prerequisite.** Gate #1 recorded in `webapp-management/work-orders/WM-INF-227.md`.

## Gate record

Gate #1: see the owning work order `webapp-management/work-orders/WM-INF-227.md` (approved by the operator 2026-12-06, placement option A confirmed by the Infra Expertenchat 2026-12-07).
