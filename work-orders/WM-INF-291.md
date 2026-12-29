# WM-INF-291 — The release carries the compose file: the workflow-templates part

WO-Format: 2

# A. Envelope

## Goal & expected outcome
- Part of `webapp-management` WM-INF-291 (the leading work order, Gate #1 recorded there). This file covers only this repository.
- The release build stores the app's compose file of the released commit in the image, so it is bound to the image digest.
- The deploy tool can judge that file against the operator-approved file before any compose command, container, migration or state change, when the caller passes a compose policy. Without a policy nothing changes.
- From the leading order, what the deploy tool and the release build must do (the approved file is called the anchor; the comparison itself is the caller's `judge`):
  - The app image carries the file with its hash, the environment and the source commit as labels. The policy, not the release, names the image the file is read from, and the image namespace is checked before the pull. Pulling this one image by digest before the verdict is allowed; it is not a pull of the app stack.
  - A label is a claim of the build. Source commit and environment must equal the commit of the release and the target; any difference stops, also for a label inherited from a base image.
  - "No file" means only that the labels are absent altogether. Labels that are present but incomplete, unreadable, too large or not matching the hash stop the release and never lead to the approved file.
  - Without a file the approved version in force runs, never an unused approval in advance, and the deploy result says so. Once the caller says a file is required, missing labels stop.
  - It checks exactly the bytes it later hands to Docker. A stop happens before the migration, before any container changes and before any state is written; the reason is a fixed code of its own, not a general failure.
  - Fixed bans, independent of any comparison, on the rendered configuration: `privileged`, `cap_add`, `devices`, `device_cgroup_rules`, `cgroup_parent`, `userns_mode`, `volumes_from`, `post_start`, `pre_stop`, `security_opt` (except exactly `no-new-privileges:true`), host modes, published ports, and external networks (the effective network name counts). An exception exists only in the policy and names the exact value. Mounts, volume drivers and external files stay restricted as before.
  - A new digest of the same repository runs only if the configuration of both images shows the same major version and a version that is not older (PostgreSQL: `PG_MAJOR` and `PG_VERSION`); otherwise the release stops. Reading never starts a container of that image.
  - An image counts as the app's own only if it equals the image namespace in the policy; services and the digests of other images come from the checked file.
  - Rollback and recreate use the file the respective release ran with (its hash is part of the release record).

## Risks
- Main risk: a dangerous change is called harmless and nobody looks at it.
- Questions for the security lens: a compose change that reaches the host, another app or a secret without an approval; a way for ops, a release or the launcher account to set or move the approved file; text from a release that reaches an operator prompt.

## Scope + non-goals
- In scope: release build, deploy tool, entry, transport, their tests and documents, changelog.
- Carried: none
- Non-goals: as in the leading work order; no launcher, approval command or policy file (they live in `webapp-management`).

## Tier · precondition / gate
- Tier: 3 (release path and deploy path of every server).

## Required evidence
- The tests of the release build and of the deploy tool pass (criterion T1 of the leading work order).

---

# B. Implementation map

## B. Implementation map

- `.github/scripts/release_build.py`, `prebuilt_target.py`, `prebuilt_target_entry.py`, `prebuilt_target_transport.py`, new `prebuilt_release_compose.py`, their tests, `docs/`, `project.yaml`, `CHANGELOG.md`.

---

# C. Orchestrator only

## Gate record

Gate #1 approved by the operator 2026-12-28 (recorded in `webapp-management` WM-INF-291, webapp-management@6e4f265a).

## Completion

- Tests (T1 of the leading work order): `tests.py --scope release-actions` PASS, 72 tests; `tests.py --scope prebuilt-target` PASS, 308 tests (WSL runner, which writes no gate file).
- Review: lenses requirements, engineering, tests, sec_review (agy/gemini-helium-medium and -high), one round plus a delta of the fixes (engineering, sec_review); 31 raised, 17 accepted, worst accepted: defect; no blocker.
- Not accepted: duplicates; by design (the file names the services, so a release receipt is checked for shape and for the migrate and one-shot services only, and the receipt is the server's own statement anyway; `service:<name>` namespaces are judged by the caller's `judge`, not by the fixed bans; a shadow run never stops a deploy); already handled by existing validation; two performance or style notes without effect.
- Change after the delta review (self-check): the pre-release test now also rejects `~` suffixes and words starting with a marker, four markers were added, the document lists them, and tests were added for this and for a timeout on a foreign image. It only refuses more than before; `prebuilt-target` rerun green.
- Carried: 1 row in `work-orders/carried.md` (short pre-release markers).
- For the server check in `webapp-management` (landing 2): add `prebuilt_release_compose.py` to every fixed SDK file list; its `judge` must stop `service:<name>` namespaces and unknown keys as privileged.
- Part B: accurate
- Lessons learned: `tests.py` runs only the last `--scope` of a call, so one scope per call; tests that pick subprocess calls by position break as soon as a call is added.
