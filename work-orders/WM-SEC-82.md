# WM-SEC-82 — refuse images that bring their own routes or backup labels: the executor

WO-Format: 2

# A. Envelope

## Goal & expected outcome
- Part of `webapp-management` WM-SEC-82 (the leading work order, Gate #1 recorded there). This file covers only the deploy
  executor in this repository.
- Docker merges the labels of an image into the labels of the container. Traefik reads routes and the nightly backup reads
  database names from container labels, so an app could take over another app's address through its image (S531).
  1. A deploy, a recreate and a rollback stop before any container starts when one image of the stack carries a label with
     the prefix `traefik.` or `backup.`, in any spelling of upper and lower case. This holds for app images, sidecars and
     third-party images alike.
  2. The refusal uses the existing code `compose_banned_setting`, for targets on `pin` and on `release`, so the poller needs
     no change. The output shows no label value.
  3. The running containers stay untouched by a refused run. A refusal does not count as a failed activation: no recovery
     and no restart follow.
  4. Labels in the compose file work and are judged as today. An image without such labels behaves as today.

## Scope + non-goals
- In scope: the executor for normal and static targets, its tests and the changelog.
- Carried: none
- Non-goals: a filter in the Traefik configuration; labels with the prefix `com.docker.compose.`; images outside the
  executor (Traefik, monitoring); a check in the release build. The launcher pin, the documentation and the applies are
  the part of the leading order.

## Tier · precondition / gate
- Tier: 3 (deploy path of every server).

## Required evidence
- WM-SEC-82-T1: tests of the executor for deploy, recreate and static target: refused for the app image, an additional
  image and a sidecar; both prefixes; mixed case; no container started or changed; the same labels in the compose file
  still pass; an image without labels passes.

---

# B. Implementation map

- `.github/scripts/prebuilt_target.py`, `prebuilt_static_target.py`, `prebuilt_target_entry.py`, their tests, `CHANGELOG.md`.

---

# C. Orchestrator only

## Gate record

Gate #1 approved by the operator 2026-12-30 (recorded in `webapp-management` WM-SEC-82, webapp-management@5abfd9d7).

## Completion
