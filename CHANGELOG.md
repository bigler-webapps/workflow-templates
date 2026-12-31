# Changelog

All notable changes to `workflow-templates` are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Consumers should pin composite-action `uses:` references to a released
tag, not `@main`. The current stable tag is v2.26.0.

---

## [Unreleased]

### Security

- The `loki` role refuses delete requests (`deletion_mode: disabled`); retention is unchanged.
  A config checksum label recreates Loki whenever the rendered config changes, so the next role run applies it.

### Added

- `promtail_mem_limit` sets the Promtail memory limit per host (default `128m`).

## [2.26.0] - 2026-12-31

### Security

- Reserve isolated slot 6 for production builds and reset its account before every registration.
  Keep its issuer key root-only and restart rootless Docker with an empty store after each reset.
  Require the registry digest to match each release image's own push receipt.
  With `github_runner_production_slot: 0` the release slot now carries `netcup-production` next to
  `netcup-deploy` and has to be listed with both labels.
- Prebuilt deploys, rollbacks and recreates reject images with Traefik or backup labels before starting any containers.

## [2.25.0] - 2026-12-30

### Changed

- Callers must supply `ts_tag` to `tailnet-connect`. Staging health keeps `tag:ci-health` and uses Playwright 1.66.1 for both the container and npm package.

### Removed

- Removed the unused MUI licence secret and build argument from shared CI, image publishing and release builds.
- Retired the `deploy-app` and `register-kuma-monitors` actions and the guarded deploy helper.

## [2.24.0] - 2026-12-29

### Added

- The primary image of a release carries the compose file of its environment, read from the verified commit, as the labels `io.bigler.webapps.compose`, `.sha256`, `.environment` and `.source`; without a file none is set (WM-INF-291).
- The prebuilt target SDK can admit that file under an opt-in `compose_policy` (enforce, shadow or recorded hash), with fixed bans on the rendered configuration and a version proof for new foreign image digests (new module `prebuilt_release_compose.py`, to be shipped with the SDK). A file can be required, a stopped release reports a compose code, and the receipt names the file that ran (`compose_source`). Without a policy the behaviour is unchanged.
- Role variable `promtail_redact_extra_expressions` (default: empty list) for the `promtail` role (WM-SEC-78). Each entry is an RE2 regex whose capture group(s) are the secret part; the config renders one `replace: '<redacted>'` stage per entry after the four built-in stages and before the debug drop, only when `promtail_redact_secrets` is true. A host without its own list renders exactly the four built-in stages. A changed list changes the config checksum label and so recreates the container. New test scope `promtail-role`.

### Removed

- Composite actions `janitor`, `deploy-traefik`, `sync-kuma-notifications`, `restic-check-local` and `backup` (WFT-CI-68). Callers pinned to an earlier tag keep working; a caller moving to the next release must drop these uses first. The helper `private_origin_keys.py` stays. The guard test for `RESTIC_` and `B2_` credential names in workflows and actions no longer has exceptions.

### Changed

- The prebuilt target transport checks the service list of an image receipt for shape only when the receipt names the release file (`compose_source: release`), and then requires the target's migrate and one-shot services; every other receipt must list the target's services. It keeps a compose refusal code instead of `target_refused` (WM-INF-291).
- `app-ci.yml` pins `pnpm/action-setup` to the commit of v4.3.0, with a matching version comment (WFT-CI-68). This is the code that already ran.

## [2.23.0] - 2026-12-22

### Added

- The GitHub runner role can give each CI slot its own system account, rootless Docker daemon and signing-key file. A dedicated release slot uses separate routing labels and an issuer caller (WFT-CI-71, WM-SEC-58).

### Changed

- `app-ci.yml` audits what the app image installs (WFT-CI-74): the `security` job now builds the app image (final stage, no container run, no tag), reads the Python distributions installed in its exported filesystem and checks their exact versions with `pip-audit==2.10.1`, one `site-packages` directory at a time. Distributions installed from a VCS checkout or a local directory, those with a non-standard version and those pip-audit skips are named as not audited; their installed dependencies are audited. The step stays the last one of the job and runs after a failed check too.
- **A caller can turn red:** an audit that cannot run, including a failed image build or a package named in `backend/requirements.txt` that the image does not contain, now fails the `security` job even with `pip-audit-blocking: false`. Findings still only warn by default, and the warning names the packages and advisories. With `pip-audit-blocking: true`, packages that come with the base image (`pip`, system packages) count as well.
- A failed image push in the release build names its kind of failure (WFT-CI-76): the `stage=docker_push` failure line ends with `detail=registry_refused`, `network_or_timeout`, `registry_server_error` or `rate_limited`, for the main and for additional images. Unknown wording keeps `detail=exit_<code>`, and the 10-minute limit keeps `detail=timeout`. The push output is read only in memory, as a bounded tail, and is never logged or stored.

## [2.22.0] - 2026-12-10

### Added

- Release images include the verified build commit in `APP_GIT_SHA` and the OCI revision label (WFT-CI-66).

### Removed

- Composite actions `restore`, `restore-source-export`, `restore-dest-import`, `restic-init` and `restic-check-b2`, and the reusable workflow `restore-cross-server.yml` (WFT-INF-5, WM-INF-234). Manual restores, the restic repository init and the B2 check run on ops; a move between hosts uses the break-glass path. Callers pinned to an earlier tag keep working; a caller moving to the next release must drop these uses first. A guard test fails when a workflow or action names `RESTIC_` or `B2_` credentials, except `backup` and `restic-check-local` (WM-INF-227, WM-SEC-42).

## [2.20.0] - 2026-11-29

### Added

The prebuilt image deploy accepts an optional `recovery` object on `Invocation`. For a staging target whose startup gate is blocked, the object decides admission before `pull`, is told before `up`, and judges the new release after the health and inventory checks (`verified`) or on failure (`failed`). Without the object, a blocked gate still refuses every deploy as before; production targets never use it (WFT-INF-2, WM-INF-178).

## [2.19.1] - 2026-11-27

### Fixed

The static prebuilt target's post-deploy container check expected six inspect fields and did not tolerate the extra newline Docker Engine appends, so every real static deployment failed with `container_inspect_invalid` after `up`. It now parses like the image target (one extra trailing newline tolerated, exactly eight fields) and additionally checks the container's working directory and Compose configuration files (`container_configuration_mismatch`) (WFT-CI-61).

### Changed

The base role manages Ubuntu apt sources using the main archive and security mirrors, and removes duplicate Ubuntu archive entries from the legacy sources list (WFT-INF-1).

## [2.19.0] - 2026-11-26

### Changed

`publish-backend-image` (release contract v1) and `publish-static-release` upload the release manifest and the static bundle with 90 days of artifact retention when the run ref is `refs/heads/main`, and 7 days for every other ref. The value is decided inside the action from the run's own ref; no input changes it. A production release stays redeployable and rollbackable for 90 days (WM-INF-153).

## [2.18.0] - 2026-11-26

### Changed

`restic-check-b2`, `restic-init` and `restore-source-export` check right after the restic install that restic is at least 0.16 and refuse to open a B2 repository otherwise (`restic_version_floor`). From 0.16 restic refreshes its locks, which makes a plain `restic unlock` safe for stale locks.

## [2.17.0] - 2026-11-02

### Fixed

Shared CI jobs bound the Vitest and pytest-xdist worker counts (`CI_TEST_WORKERS_CAP`, lowered per app through the new `frontend-test-max-workers` and `backend-test-max-workers` inputs). E2E stacks are labelled and stopped before the artifact uploads, because a cancelled job can end while it walks its `if: always()` tail; the runner janitor removes the leftovers.

## [2.16.0] - 2026-11-02

### Added

The `github_runner` role installs `gh-runner-drain.sh` (begin, extend, status, end) and an expiring drain marker. A drained runner deregisters its idle slots through the GitHub API (GitHub refuses a runner that is running a job), blocks every re-registration until the marker is removed or has expired on its own, and reports a slot busy while GitHub or a local worker says so. `jit-config.sh` gains `--deregister-if-idle`, and the slot unit waits in `ExecStartPre` without a start timeout while drained.

## [2.15.0] - 2026-11-02

### Fixed

The management daemon cleanup commands name their own `tsmgmt0` interface, preserving the default daemon's `tailscale0` address.

### Added

The Tailscale roles expose netfilter mode, DNS ownership and automatic-update preferences. The `runner_tailnet_firewall` role installs a persistent Ansible-owned IPv4/IPv6 policy, and `runner_tailnet_binding` adds periodic route reconciliation, bounded recovery and `/etc/tailnet-runner/job-up-args` for job joins.

### Changed

The nine nested `tailnet-connect` consumers now pin `@v2.15.0`.

## [2.14.0] - 2026-10-26

### Fixed

The Loki role bounds WAL replay and per-stream ingestion memory, makes the container memory limit configurable, and supports a guarded one-time WAL discard for recovery.

### Changed

Loki retention and Go memory limits can be tuned per host; monitoring can retain logs for 14 days.

The `deploy-traefik` action builds the host `.env` from an explicit allowlist (`secrets_allowlist` input, default the six keys the infrastructure stack uses) instead of a denylist; runner GitHub App credentials and the management auth key can never be admitted, whatever a caller passes.

### Added

The `ufw` role can opt in to a persistent `DOCKER-USER` filter that limits Docker-published web ports to Cloudflare's maintained IP ranges and the tailnet IPv4 range.

The `runner_tailnet_binding` Ansible role binds SSH and rsync traffic to tailnet hosts to the per-job `tailscale0` interface and routes that traffic through a dedicated policy table.

### Changed

The `tailscale_mgmt_route_pin` variable can disable the management daemon route pin on hosts using per-job tailnet interface binding; it defaults to enabled.

Promtail redacts reset and invite tokens, gallery `k` query values, and Kuma
webhook secrets from Docker logs before shipping them to Loki.

### Changed (WM-INF-98: the runner's two tailscale daemons)

**`runner_tailnet_binding` gives the management address its own routing table**
(default 54, `100.64.0.0/10 dev tsmgmt0`) instead of leaving rule 5254 on the
shared table 52, so neither daemon's writes to table 52 can misroute management
traffic. The route script adds the new rule before removing the old one, is
idempotent, and removes stale priority-5254 selectors by their full selector. The
unit now re-runs when either `tailscaled.service` or `tailscaled-mgmt.service`
restarts. New variables: `tailnet_binding_mgmt_interface`,
`tailnet_binding_mgmt_route_table`. The per-job table 53 and rule 5255 are unchanged.

**`tailnet-connect` and `deploy-app` fail loudly instead of joining a dead
interface.** When the default daemon is `Running` and tagged but carries no tailnet
IPv4 on `tailscale0`, the probe step now fails at once with one message (restart
`tailscaled` on the runner) and never runs `tailscale up`, `reset` or any other change
against the shared daemon; before, `deploy-app` skipped the join and failed later with
`getifaddrs: tailscale0: no suitable addresses`, and `tailnet-connect` fell through to
a join. All other states (CLI absent, not running, other tag) take the existing join
path. `deploy-app` compares `inet <ip>/` with a bash pattern, no longer needing `grep`.
Consumers pick this up by bumping their pin to `v2.14.0`.

## [2.13.1] - 2026-10-17

### Security

**`deploy-app` and `deploy-traefik` no longer leave the generated runtime
`.env` in the runner workspace** (WFT-CI-42; closes S269 and the deploy part
of S435). The file is generated in a private `mktemp -d` directory under
`RUNNER_TEMP` (`generate-env --output`), excluded from the workspace rsync,
written on the server to a temporary file and moved into place atomically
with mode 0600, and the local copy is removed in an `always()` step even when
the deploy fails. No input changes; consumers pick it up by bumping their
pin to `v2.13.1`. The tag points at `2e4b8e7` and does not contain the
Unreleased promtail change above.

## [2.13.0] - 2026-09-20

### Added

**`janitor` composite action gains an optional `image_retention` input**, passed
through to `janitor.sh` as `JANITOR_IMAGE_RETENTION`. Staging's disk hit 93%
two nights running (2026-09-20) even after the janitor's existing prunes ran
clean -- the box is deploying enough app versions that the shared
keep-newest-3-per-repository default, sized for prod's rollback needs, no
longer leaves staging enough headroom. Every host previously got the same
hardcoded 3; this lets a caller tune it per host without touching `janitor.sh`
itself (which already reads the env var, unchanged since INF-51). Empty
(the default) preserves the existing behaviour for every current caller --
backwards-compatible, no consumer needs to change. The new value is
validated (empty or digits-only) before it reaches the remote SSH command
string it's interpolated into.

## [2.12.0] - 2026-08-29

### Added

**`publish-backend-image` gains two survey-specific Vite build-arg inputs**
(`WFT-CI-28`). CI-9/10/11 moved backend image builds onto the GitHub runner via
this composite action, whose `docker build` invocation only ever forwarded ONE
hardcoded app-specific build-arg (`vite_app_mui_license_key`). jg-ferien's own
Dockerfile declares two more Vite build-time `ARG`s
(`VITE_SURVEY_APP_API_BASE_URL`, `VITE_SURVEY_APP_SITE_SLUG`) for its native
survey integration — with no input to receive them, Docker baked in empty
strings, which `useSurveyRuntime.js` reads as "survey not configured" and
renders that error to every visitor of jg-ferien's production `/survey` page.
Fix: two new optional inputs (`vite_survey_app_api_base_url`,
`vite_survey_app_site_slug`), mirroring the existing MUI-key pattern exactly —
default empty string, so the other 18 callers (none of which declare these
`ARG`s) are structurally unaffected. Consuming this requires the caller's own
workflow to resolve the correct per-environment value and pass it explicitly
(see jg-ferien's `JG-CI-1`, which reuses `generate-env` for that resolution
rather than duplicating its precedence rules).

## [2.10.3] - 2026-08-18

### Fixed

**`restore-source-export`'s host-scoped resolution (INF-31) assumed the inventory
target name equals the source's OS hostname — it doesn't, for main-prod (INF-32).**
`backup.py` tags every restic snapshot with `os.uname().nodename`. Verified live:
`innoservice-prod`'s OS hostname matches its inventory name, but main-prod's is
`app-server` — a legacy naming leftover. INF-31's `--host <source_target>` filter
therefore still found zero snapshots for every main-prod-sourced restore. Fix: a
new optional `restic_host` input (default: fall back to `source_target`), set from
webapp-management's own `project.yaml` (`infra.servers.main-prod.restic_host:
app-server`) for the one host that diverges.

## [2.10.2] - 2026-08-18

### Fixed

**`restore-source-export`'s "latest" snapshot resolution was host-blind (INF-31).**
All backup targets (main-prod, innoservice-prod, research-prod) share one B2
restic repository, serialised nightly with research-prod running last.
`sort_by(.time) | last` in the resolve step picked the globally-newest
snapshot regardless of host — once research-prod began originating its own
nightly backups, its snapshot became the systematic "latest" for every
restore, causing `sync-staging` to fail `No dump matching` for every
main-prod app. Fix: filter by `--host <source_target>` before sorting
(`backup.py` already tags every snapshot with `--host $(hostname)`).

### Changed

**CI database default flipped from `postgis/postgis:14-3.1` to `postgres:14` (CI-16).**
`app-ci.yml`'s `db-image` default ran every consumer's CI database on a
PostGIS image regardless of whether the app used GeoDjango. Measured on
staging 2026-08-17: 13 of 14 app databases carried PostGIS extensions
installed by the image at initdb, not by any app; real app-owned geometry
columns exist in hram only. The three repos that do need PostGIS (hram,
jg-ferien, kerzenziehen) now pin `postgis/postgis:14-3.1` explicitly via
their own `db-image` input.

## [2.10.1] - 2026-08-17

### Fixed

**Backup verification marker was never detected (INF-25).** INF-24 gated the
`backup` action's "Verify backup" step on `backup.py` printing a
`B2_SNAPSHOT_CREATED=<id>` marker line, detected via `grep -q
'^B2_SNAPSHOT_CREATED='`. `backup.py` only ever emits that line through its
`log()` helper, which prepends a `[HH:MM:SS] ` timestamp — the anchored
pattern can never match a timestamp-prefixed line. Net effect: verification
silently stopped running for every backup target the moment INF-24 shipped,
while the workflow still reported success (a skipped step is not a failing
step). Found on the first real dispatch after INF-24 landed (main-prod, run
`32041063909`, 2026-08-17) — this is not a `2.10.0` regression, `2.9.1`
already shipped the bug; `2.10.0` just hadn't been re-tested live yet.
Fix: drop the `^` anchor. `.github/scripts/test_backup_action.py`'s prior
assertion pinned the buggy anchored string as required — the test itself is
why this shipped unnoticed — replaced with a behavioral test that runs the
actual extracted grep pattern against a realistic `log()`-formatted line.

## [2.10.0] - 2026-08-17

### Added

**`restic-check-local` and `restic-check-b2` composite actions** (INF-23). A damaged
B2 pack was found live on 2026-08-17, by accident — the estate's only existing check
(`verify_backup.py`) streams just the latest snapshot's dump files through `gzip -t`;
it never looked at repository-level integrity (packs no current snapshot reads, the
index, or the local repository at all, which had never been checked by anything).
`restic-check-local` runs a full `restic check --read-data` over SSH against a
target's local repository every run (cheap — local disk I/O, no B2 egress). Meant to
be matrixed once per backup target. `restic-check-b2` runs `restic check
--read-data-subset=<n>/<of>` directly on the runner (no SSH — B2 is
internet-reachable) against the ONE shared B2 repository; deliberately a single,
un-matrixed action, since checking the same shared repository once per target would
triple egress cost for zero extra coverage. The rotating subset means the whole B2
repository gets read once every `of` runs instead of downloading it whole every time.
Both actions are strictly read-only — never `restic repair`, `prune`, `forget`, or
`unlock`; detection only, repair stays a separate operator action.

### Fixed

**Cross-server restores now reject incomplete dump handoffs** (CI-10). The source
export records the SQL gzip's byte size and SHA-256 in its encrypted manifest, and
the destination verifies both values on-host before invoking `restore.py`. The
restore script independently fails after migrations if any public base table lacks
a primary key, covering a source dump that was already incomplete when its checksum
was recorded. The exact historical loss hop remains unmeasured; these checks are
deliberately hop-agnostic across export, artifact transport, SCP, and extraction.

**`backup` action: verification no longer skips on a retention-only failure** (INF-24).
`backup.py` dumps, backs up, and prunes both a local and a B2 restic repository in
one script; the composite action gated its verify step on `run_backup`'s overall
exit status, so a `restic forget --prune` failure on the shared B2 repository (e.g.
another concurrent target holding its exclusive lock) silently skipped integrity
verification of a snapshot that had, in fact, already been created successfully.
Observed live: main-prod's prune lost a lock race against research-prod's, and the
run reported `RUN_BACKUP_OUTCOME: failure, VERIFY_BACKUP_OUTCOME: skipped` even
though the B2 snapshot was fine. Fix: `backup.py` now prints an unconditional
`B2_SNAPSHOT_CREATED=<id>` marker line the instant a B2 snapshot exists — before
the retention step that can still fail the run overall — and the `run_backup` step
captures its own output to set a new `snapshot_created` output; `verify_backup`
now gates on that instead of `run_backup`'s outcome. A retention failure still
fails the run (unchanged); it just no longer hides whether the data itself is good.
The step summary now shows "B2 Snapshot Created" as its own line so the two
failure shapes ("snapshot created, verified, retention failed" vs "snapshot never
created") read as different reds. Existing pinned tags are unaffected until a
caller bumps its pin; `verify_backup.py`'s own logic (INF-17) is unchanged — only
when it is invoked.

**Deploy workflows now publish the image they deploy** (CI-11). CI-9/CI-10 built
a pull-based deploy on the assumption that CI runs before every deploy — it
doesn't, here: `app-ci.yml` triggers on `pull_request` only, while a deploy
workflow triggers on `push`. Since this estate commits directly to `develop`,
no image was ever published before a deploy tried to pull one; observed live
across four app repos on 2026-08-08, harmlessly (existing containers kept
running). Fix: the publish logic is now a shared `publish-backend-image`
composite action, called both from `app-ci.yml` (unchanged) and, per consuming
repo, as a new step in the deploy workflow's own job — same job, same runner,
so step order alone guarantees the image exists before `deploy-app`'s pull.
Also fixes `github.sha` being used as the image tag: a `workflow_dispatch`
deploy explicitly checks out a different ref than the one that triggered it,
so the tag now comes from `git rev-parse HEAD` after checkout in both callers.
`deploy-app` gains a new required `image_tag` input; existing pinned tags are
unaffected until a caller bumps its pin and adds the publish step.

### Added

**GHCR publishing with the built-in workflow token** (CI-10). `app-ci.yml` and
`deploy-app` now authenticate to GHCR with each run's short-lived
`GITHUB_TOKEN`; the CI-9 `GHCR_TOKEN` secret requirement is removed. Published
images are labelled with `org.opencontainers.image.source` so GitHub links a new
private package to its source repository deterministically. Callers must grant
`packages: write` to the reusable-workflow and deploy callers; existing pinned
release tags do not receive this change until the operator releases and callers
update their pins.

**`sync-kuma-notifications`: SMTP inputs** (INF-8). Seven new optional inputs
(`smtp_host`, `smtp_port`, `smtp_secure`, `smtp_username`, `smtp_password`,
`smtp_from`, `smtp_to`), each exposed to `kuma_sync.py notifications` as the
matching `SMTP_*` environment variable — same contract as the existing
`discord_webhook_url` → `${DISCORD_WEBHOOK_URL}` mapping. All optional with an
empty default, so an existing caller that never sets them sees no behaviour
change. Lets a consumer's `notifications.yml` declare an `smtp`-type
notification without embedding credentials in the file.

Background: `notifications.yml`'s only `default: true` channel was Discord,
which the operator does not read — the estate's alerting looked complete while
routing into a void. This is the plumbing for repointing that default to email;
the consumer-side wiring (webapp-management) is a separate change.

### Fixed

**`kuma_sync.py`: stop rewriting every monitor on every run** (CI-4). The client
library converts a monitor's `type` into a `MonitorType` enum **on read**, while
the script sends the plain string `"http"`. `_monitor_changed` compared
`str(current)`, and for a `(str, Enum)` member that is `"MonitorType.HTTP"` — so
every monitor differed on every run, `unchanged` was never reported once, and
each sync performed a full write pass of all ~57 monitors against Kuma's
single-threaded Socket.IO server. Enum values are now compared by `.value`.

Also in this fix:

- `notificationIDList` is compared as an id **set**, equal across the list,
  dict-keyed-by-id and dict-of-bool forms. A `false` value means *not assigned*
  and still counts as drift, so un-assigning a relay in the Kuma UI is corrected
  rather than ignored.
- `_monitor_changed` now logs which key differed and both values, so the next
  permanent diff is answered by reading the run log.
- `_retry_call` reconnects between attempts. It previously received an
  already-bound method of the dead api object, so once the socket wedged every
  remaining attempt was a guaranteed failure; retries now resolve the method by
  name against a `Session` holding the live connection.
- New overall run budget (`KUMA_SYNC_BUDGET_SECONDS`, default 600) aborts a
  wedged run in a minute or two with a clear message and a non-zero exit instead
  of grinding for 24 minutes. The abort deliberately skips the prune, matching
  the existing incomplete-declared-set safety.
- First tests for this script: `scripts/tests/` (30 cases).

**`base` role: stop upgrading the transport the play runs over** (collection
`0.5.1` → `0.5.2`). The role's "Apt update and upgrade" task upgraded the
`tailscale` package; its postinst restarts `tailscaled`, which serves the
Tailscale-SSH session Ansible connects through, so the play terminated its own
connection (`UNREACHABLE! "Data could not be sent to remote host"`). Every
first `ansible-provision` run against a host failed this way, and the retry only
passed because the package was already current.

New role variable `base_apt_hold_packages` (default `[tailscale]`): those
packages are `dpkg`-held for the duration of the apt upgrade and released in an
`always` block, so no failure path can leave a host frozen on an old daemon.
Only installed packages are held, so a fresh host is a clean no-op. Their
upgrade path is unchanged and unaffected — the weekly `maintenance` workflow
runs apt detached with reconnect-tolerant polling, and the CI runner has its own
local os-maintenance timer; neither goes through Ansible.

`always` cannot run if the Ansible controller itself dies (CI cancellation,
runner crash), which would leave a real hold behind — and both upgrade paths
above respect dpkg holds silently. A host-side `systemd-run` timer
(`base_apt_hold_safety_net`, default `60min`) releases the holds independently
of the controller, bounding that window instead of leaving the host frozen
until the next operator-gated provision.

Root cause and evidence: `webapp-management/work-orders/INF-5.md`.

### Removed (BREAKING)

Deleted the three deprecated root-SSH provisioning composite actions, fully
superseded by the Ansible path (`webapp-management/ansible/site.yml` via the
`biglerconsult.infra` collection) run from `ansible-provision.yml`:

- `actions/provision-server` — fresh-host bootstrap (used unsigned `curl | sh`
  Docker install; SSHed as root)
- `actions/update-server` — idempotent re-apply (SSHed as root)
- `actions/sync-ssh-access` — `authorized_keys` sync from `access/*.pub`
  (now handled by `site.yml` pre_tasks)

No consumers remained at deletion time (verified across all repos). Existing
release tags (≤ v2.0.4) still contain these actions, so pinned references are
unaffected; only `@main` consumers — of which there are none — would break.

## [2.4.0] - 2026-06-19

### Added

**`deploy-app`: `skip_migrate` input** — new optional boolean input (default `false`).
When set to `true`, the post-deploy `manage.py migrate --noinput` step is skipped.
Use for non-Django apps (static sites, pure-frontend services) that have no `backend`
service in their `docker-compose.yml`. All existing callers are unaffected (default
preserves previous behaviour).

## [2.0.3] - 2026-05-24

### Added

`kuma_sync.py` now auto-derives **staging** Kuma monitors from
`project.yaml` `environments.staging.domains`, in addition to the
existing production-monitor derivation.

**Background**: pre-v2.0.3, only production monitors were
auto-generated (`<prefix>-frontend`, `<prefix>-healthz` pointing at
`environments.production.domains[0]`). Staging deployments had no
uptime monitoring unless declared manually via `monitoring.extra`.

### Behaviour

For each project.yaml where `environments.staging.domains` is non-empty,
the following monitors are now auto-created on next
`register-kuma-monitors` run:

```
<name_prefix>-staging-frontend  → https://<staging-domain[0]>
<name_prefix>-staging-healthz   → https://<staging-domain[0]><healthz_path>
```

Defaults (interval, max_retries, retry_interval, healthz_path,
name_prefix) follow the same `monitoring:` overrides as production.

### Opt-out

Apps that don't want auto-staging monitors can opt out via:

```yaml
monitoring:
  skip_staging: true
```

Implicit-skip: when `environments.staging.domains` is missing or empty
(e.g. apps without a staging environment), no staging monitors are
created — no opt-out required.

### Migration

For each caller pinned to `register-kuma-monitors@v2.0.1`:

```diff
-uses: ...register-kuma-monitors@v2.0.1
+uses: ...register-kuma-monitors@v2.0.3
```

No input contract changes. After the bump, the next
`workflow_dispatch` (or any `monitoring/**` / `project.yaml` change
that trips the paths-filter) creates the staging monitors. Apps using
the legacy `monitoring/monitor.yml` (currently: `hram`) are unaffected
— derivation only runs when `monitor.yml` is absent.

### Security

Audit pass 2026-05-24 (sec_reviewer) addressed 5 P2 findings in
workflow-templates. Behaviour-preserving hardening; no input contract
changes for the kuma sync composites.

- **INFRA-NEW-tailscale-version-latest**: `tailscale/github-action` had
  `version: latest` in 12 composites, downloading the Tailscale client
  binary from the Tailscale CDN at runtime without pinning. Pinned to
  `version: "1.98.3"` across all 12 composites
  (`backup`, `deploy-app`, `deploy-traefik`, `janitor`, `maintenance`,
  `provision-server`, `register-kuma-monitors`, `restore`,
  `restore-dest-import`, `sync-kuma-notifications`, `sync-ssh-access`,
  `update-server`). The action validates the binary hash when an
  explicit version is supplied.
- **INFRA-NEW-restore-xserver-stale-ssh-key**: removed the now-unused
  `ssh_private_key: ${{ secrets.SSH_PRIVATE_KEY }}` line from
  `restore-cross-server.yml`. `restore-dest-import` is
  Tailscale-SSH-only since v2.0.0 and silently ignored the input, but
  the secret reference still appeared in the `with:` block.
- **INFRA-NEW-ops-scripts-ref-mutable**: `restore-cross-server.yml`
  `ops_scripts_ref` default changed from `'main'` (moving ref) to `''`,
  with a hard-fail in the `validate` job that rejects empty values and
  anything that isn't a FULL 40-char commit SHA or a SemVer tag (`v1.2.3`
  or `v1.2.3-rc1`). Short SHAs are deliberately rejected because 7-char
  hex strings can collide with branch names (`cafe123`, `feedbed1`),
  defeating the drift-prevention goal. Prevents silent prod-host drift
  via webapp-ops-scripts main. No external callers —
  `webapp-management/.github/workflows/restore-cross-server.yml` is a
  separate `workflow_dispatch` orchestrator and does not call this
  reusable workflow.
- **INFRA-NEW-provision-curl-pipe-sh**: `provision-server` composite is
  now formally DEPRECATED in the action description and refuses to run
  unless the caller passes `legacy_acknowledge: true`. The unsigned
  `curl https://get.docker.com | sh` pipeline remains as break-glass
  only; supported path is `webapp-management/.github/workflows/ansible-provision.yml`.
- **INFRA-NEW-kuma-prune-injection**: `sync-kuma-notifications` and
  `register-kuma-monitors` previously interpolated `inputs.prune`,
  `inputs.config_path`, and `inputs.project_yaml_path` directly into
  the shell body via `${{ ... }}`. Routed through `env:` (S20-pattern)
  so caller-supplied values containing shell metacharacters cannot
  escape the variable.

### Fixed (pre-existing, discovered during security review)

- `restore-cross-server.yml` reusable workflow's `dest_import` job did
  not pass `ts_oauth_client_id` / `ts_oauth_secret` to
  `restore-dest-import`, which has required these inputs since v2.0.0
  (Tailscale-SSH-only). The workflow had zero external callers, so the
  latent runtime breakage never surfaced. Added `TS_OAUTH_CLIENT_ID`
  and `TS_OAUTH_SECRET` to the workflow `secrets:` declaration and
  forwarded them into the composite call site.
- `restore-cross-server.yml` self-checkout `ref:` (used to load
  `./.github/actions/...` composites inside both `source_export` and
  `dest_import` jobs) was pinned to a pre-v2.0.0 SHA
  (`7177b1a6...`). That tree carried the legacy `restore-dest-import`
  with `ssh_private_key: required: true` and no Tailscale inputs —
  meaning the v2.0.0 composite contract documented in v2.0.0's
  CHANGELOG was never actually loaded by this workflow. Bumped to
  `e989af5fd68f6c8baa8ce24bba7ccd2a6735e6da` (v2.0.2). Phase 2 (v2.0.3
  release tag cut) will bump it again to the v2.0.3 SHA.

---

## [2.0.2] - 2026-05-24

### Fixed

`deploy-app` server-side lock-file is now **server-wide** instead of
per-REMOTE_PATH (per-app).

**Background**: pre-v2.0.2 the lock was `/tmp/deploy-${REMOTE_PATH-slug}.lock`,
so each app had its own lock. When 7 apps push dependency bumps to
`develop` simultaneously (e.g. a bulk `django-core-micha` version bump
across all tenants), 7 docker builds run in parallel on a single staging
server. With ~700MB peak memory per build, this exceeds a 3.7GiB server
and triggers OOM-cascades (systemd-journald died, full reboot needed).

GitHub Actions `concurrency.group` is repository-scoped — it doesn't
help across 7 different app repos. Server-side flock is the only
cross-app coordination point.

### Change

```diff
-LOCK_NAME="$(printf '%s' "$REMOTE_PATH" | sed 's|/|_|g; s|^_||')"
-LOCK_FILE="/tmp/deploy-${LOCK_NAME}.lock"
+LOCK_FILE="/tmp/deploy-server.lock"
```

Effect:
- rsync still runs parallel (low memory)
- docker build + compose up + migrate **serialize** across all apps
  on the same server
- 7-app bulk-push wave: ~7 × 2min = ~14 min total wall time
  instead of failed-with-OOM at the 4th-5th simultaneous build

### Migration

For each caller pinned to `@v1.11.1` or `@v2.0.0` deploy-app:

```diff
-uses: ...deploy-app@v1.11.1
+uses: ...deploy-app@v2.0.2
```

No input contract changes from v1.11.1 → v2.0.2. Just bump the tag.

---

## [2.0.1] - 2026-05-24

### Fixed / Refactored

`register-kuma-monitors` and `sync-kuma-notifications` switch from
SSH-tunnel-into-Kuma (`ssh -fNL 3001:localhost:3001`) to **direct HTTPS
over Tailnet** via Tailscale Serve.

**Background**: v2.0.0 made these two composites Tailscale-SSH-only.
But the SSH-tunnel pattern continued to require ssh_host/ssh_user
inputs that pointed at the Kuma server. If the secret carried a
public IP (not a Tailnet hostname), v2.0.0 would fail at the
SSH-handshake step with `Permission denied (publickey,password)`.
v2.0.1 removes the SSH layer entirely.

**Architectural change**: Kuma host (today: staging) runs
```
tailscale serve --bg --https=8443 http://localhost:3001
```
which exposes Kuma as `https://<host>.tail990d7f.ts.net:8443` to any
tailnet member. CI joins tailnet ephemerally and calls the URL
directly — no SSH, no port-forward, no `pkill` cleanup.

### Inputs changed (breaking)

Both composites:

- **Removed**: `ssh_host`, `ssh_user`
- **Added**: `kuma_url` (default `https://staging.tail990d7f.ts.net:8443`)

Callers must drop ssh_host/ssh_user lines; kuma_url default is fine
for staging-hosted Kuma.

### Migration

For each caller pinned to `@v2.0.0`:

```diff
- uses: ...register-kuma-monitors@v2.0.0
  with:
    config_path: monitoring/monitor.yml
-   ssh_host: ${{ secrets.KUMA_SSH_HOST }}
-   ssh_user: ${{ secrets.KUMA_SSH_USER }}
    ts_oauth_client_id: ${{ secrets.TS_OAUTH_CLIENT_ID }}
    ts_oauth_secret: ${{ secrets.TS_OAUTH_SECRET }}
    kuma_user: ${{ secrets.KUMA_AUTOMATION_USER }}
    kuma_password: ${{ secrets.KUMA_AUTOMATION_PASSWORD }}
+   # kuma_url defaults to staging-tailnet; no override needed
```

Plus: `KUMA_SSH_HOST`, `KUMA_SSH_USER`, `KUMA_SSH_PRIVATE_KEY` GH-env
secrets become orphaned. Cleanup in a follow-up pass.

### Why this is "the right way"

v1.x: SSH-tunnel to private port. Works, but requires SSH-tunnel
plumbing, key auth, port-forwarding, cleanup-pkill. Three layers of
abstraction for what is fundamentally "talk HTTP to a service".

v2.0.0: same SSH-tunnel-pattern but with Tailscale-SSH auth. Inherits
all of v1.x's complexity, fails when KUMA_SSH_HOST is a public-IP.

v2.0.1: direct HTTPS via Tailnet. Auth is Tailnet-identity (ACL-gated),
transport is plain HTTPS with Let's-Encrypt-issued cert. Two layers
instead of five.

---

## [2.0.0] - 2026-05-24

### Breaking — Tailscale-SSH-only across all SSH-using composites

`ssh_private_key` (and `ssh_private_key_root` on update-server) input
is **removed** from every SSH-using composite. Authentication is
Tailnet-identity-based via tag:ci-deploy and the tailnet ACL
`ssh:`-section (Tailscale-SSH server-side, OpenSSH client reports
`Authenticated using "none"`).

`ts_oauth_client_id` + `ts_oauth_secret` change from optional to
**required** on every SSH-using composite. The runner joins the
tailnet ephemerally via OIDC at the start of each composite, then all
remote operations use plain `ssh user@<host>.tail990d7f.ts.net`.

The previously-experimental `tailscale ssh`-wrapper + rsync-flag-
translation script in `deploy-app` v1.11.x is **removed**. v2.0.0
uses plain `ssh` everywhere — simpler, no wrapper. Tailscale-SSH
server-side intercepts SSH connections at the WireGuard layer and
authorises the Tailnet identity before any OpenSSH auth method is
tried; the client doesn't need to know about Tailscale's SSH CA.

### Composites in this release

| Composite | Notes |
|---|---|
| deploy-app | Simplified — drops the /tmp/ts-ssh-rsync wrapper. rsync uses `-e ssh`. |
| deploy-traefik | Tailscale-SSH-only. |
| janitor | Tailscale-SSH-only. **GHA-validated on main-prod.** |
| update-server | Tailscale-SSH-only. SSHes as **root** — requires Tailnet ACL ssh:-rule to include `users: ["root"]`. |
| sync-ssh-access | Tailscale-SSH-only. SSHes as **root** — same ACL requirement. |
| maintenance | Tailscale-SSH-only. Uses deploy + sudo (NOPASSWD via biglerconsult.infra.deploy_user role). |
| backup | Tailscale-SSH-only. |
| restore + restore-dest-import | Tailscale-SSH-only. |
| sync-kuma-notifications | Tailscale-SSH-only. `ssh -fNL` port-forward works over plain ssh (not `tailscale ssh`). |
| register-kuma-monitors | **First Tailnet adoption** — was raw-SSH only in v1.x. Now Tailscale-SSH-only. |

### Not migrated (intentional)

- **provision-server** — bootstrap-before-Tailnet-membership. Public-IP
  SSH-key path stays (the host hasn't joined the tailnet yet on first run).
  v1.10.x line continues.
- **restore-source-export** — never SSHes (pulls restic directly from B2
  to runner). No change needed.

### Caller migration

For each caller pinned to `@v1.x.x`:

1. Add `ts_oauth_client_id` + `ts_oauth_secret` inputs (sourced from
   `proton://Projekt Webapp-Management/Cloudflare API/ts_oauth_*` via
   sync-secrets to GH-env-secrets).
2. Drop `ssh_private_key` / `ssh_private_key_root` input.
3. Set `ssh_host` to the Tailnet hostname (`<target>.tail990d7f.ts.net`).
4. Bump `@v1.x.x` → `@v2.0.0` (or `@v2` floating).

### Tailnet ACL prerequisite

Composites that SSH as `root` (update-server, sync-ssh-access) require
the tailnet ACL `ssh:`-section to include `root` in the users[] list
for tag:ci-deploy → tag:server-*. The security posture is unchanged
from v1.x (CI had `ssh_private_key_root` in secrets); the auth method
just moves from key-based to Tailnet-identity-based.

### Errata

The v1.0.0 CHANGELOG-note ("v2.0.0 will remove the public-IP SSH
fallback") understated the scope. v2.0.0 doesn't just remove the
fallback — it removes the SSH-key auth entirely. The public-IP path
was already a defensive fallback in v1.x; with v2.0.0 there's no
key-based auth path at all (except provision-server, which is
out-of-scope).

---

## [1.11.1] - 2026-05-24

### Fixed

`deploy-app` v1.11.0 rsync step failed because `rsync -e "tailscale ssh"`
invokes the remote-shell tool with ssh-style flags (`-l <user> <host>`),
and `tailscale ssh` only accepts `[user@]<host>` form. Symptom:

```
flag provided but not defined: -l
SSH to a Tailscale machine
USAGE
  tailscale ssh [user@]<host> [args...]
rsync error: error in rsync protocol data stream (code 12)
```

v1.11.1 installs a small wrapper script `/tmp/ts-ssh-rsync` before the
rsync step that translates `-l user host args...` to
`tailscale ssh user@host args...`. The wrapper also silently drops
ssh-style `-p`/`-i` flags rsync may inject (Tailnet doesn't need them).
File-secret and docker-compose steps are unaffected — they invoke
`tailscale ssh user@host bash <<EOF` directly with the canonical
`user@host` form.

Callers already on `@v1.11.0` should bump to `@v1.11.1`. The
ts_oauth_* secrets and project.yaml-derived ssh_host remain unchanged.

---

## [1.11.0] - 2026-05-23

### Added

`deploy-app` composite action gains **Tailscale-SSH-only** auth path. The
runner joins the tailnet ephemerally via OIDC (`tailscale/github-action@v3`,
`ts_oauth_client_id` + `ts_oauth_secret` inputs, now **required**) and uses
`tailscale ssh deploy@<host>` for rsync + remote docker compose orchestration.
Tag-based identity (`tag:ci-deploy → tag:server-*` as `deploy`) replaces
key-based auth — auth decisions live in the tailnet ACL `ssh:`-section.

`ssh_host` becomes optional. When empty, the composite derives the Tailnet
hostname from `project.yaml` → `environments[env].server` +
`.tail990d7f.ts.net` suffix. Explicit `ssh_host` input still works as an
override (e.g. for ad-hoc Tailnet hostnames).

`ssh_user` becomes optional with default `deploy` (matches the
`biglerconsult.infra.deploy_user` ansible role default).

### Removed

`ssh_private_key` input. v1.11.0 has no key-based SSH path at all.

`🔑 Write SSH key` and `⚙️ Add known hosts` steps. Tailscale-SSH cert flow
replaces both — host identity is handled by Tailscale's SSH-CA, and no
per-runner private key exists.

`appleboy/ssh-action` calls in `🔐 Provision optional file secrets` and
`🐳 Build, restart & migrate`. Both steps now use inline `tailscale ssh
deploy@<host> bash <<EOF`-heredoc pattern. File-secret contents are
base64-encoded locally and decoded remote-side, so multi-line PEMs survive
the stdin transport intact.

### Errata

The v1.9.0 CHANGELOG-note ("last of SSH-using composite actions to gain
Tailnet support") was incorrect — `deploy-app` was overlooked. v1.11.0
closes that gap. The v1.x Tailnet migration is now genuinely complete
across:

- janitor (v1.1.0)
- maintenance (v1.2.0)
- sync-ssh-access (v1.3.0)
- update-server (v1.4.0)
- sync-kuma-notifications (v1.5.0)
- backup (v1.6.0)
- deploy-traefik (v1.7.0 idempotent up + v1.9.0 Tailnet)
- restore + restore-dest-import (v1.8.0)
- provision-server (v1.10.0)
- **deploy-app (v1.11.0)** ← this release

`register-kuma-monitors` still uses raw SSH and is scoped for a future
v1.12.0 release. `restore-source-export` has no SSH and remains unchanged.

### Breaking

`ssh_private_key` removal is a breaking change for any caller that has not
already populated `ts_oauth_client_id` + `ts_oauth_secret`. Callers must:

1. Pin to `@v1.11.0` (or `@v1`-floating once advanced).
2. Drop `ssh_host` / `ssh_user` / `ssh_private_key` lines from the caller's
   `uses:` block — or keep `ssh_host` only as an explicit Tailnet-hostname
   override.
3. Pass `ts_oauth_client_id` + `ts_oauth_secret` (synced from
   `proton://Projekt Webapp-Management/Cloudflare API/ts_oauth_*` via
   `sync-secrets` into the app's per-environment GitHub secrets).
4. Server-side prerequisite: `tailscale up --ssh` is active and the tailnet
   ACL `ssh:`-section authorises `tag:ci-deploy → tag:server-*` as `deploy`
   (see webapp-management ansible group_vars/all.yml).

The v1.10.x line keeps working for callers that need more migration runway.

---

## [1.10.0] - 2026-05-23

### Added

`provision-server` composite action gains the same three optional Tailnet
inputs (`ts_oauth_client_id`, `ts_oauth_secret`, `ts_tag`). Less
commonly applicable than the other migrated actions — provision-server
typically runs against a brand-new host that hasn't joined the tailnet
yet, in which case the inputs stay empty and the action SSHes via the
caller-provided ssh_host (public IP). For the rare break-glass case
where Ansible-Foundation needs to be re-applied to an already-
tailnet-connected host, the Tailnet path is now available.

### Removed

The pre-create-wireguard-subdir block in the bootstrap script is gone.
WireGuard was retired across all bigler-webapps servers earlier today
in favor of Tailscale — a fresh-bootstrap host has no need for that
bind-mount directory.

Backwards-compatible. Existing callers without ts_oauth_* inputs see
no behavior change beyond the wireguard-subdir cleanup.

---

## [1.9.0] - 2026-05-23

### Added

`deploy-traefik` composite action gains the same three optional Tailnet
inputs (`ts_oauth_client_id`, `ts_oauth_secret`, `ts_tag`). When
provided, the runner joins the tailnet ephemerally before rsync + SSH
into the target server. The idempotent `up -d --remove-orphans` flow
introduced in v1.7.0 is unaffected by the network-path swap.

Last of the SSH-using composite actions to gain Tailnet support. After
this release, the v1.x line is feature-complete on Tailnet opt-in
across:

- janitor (v1.1.0)
- maintenance (v1.2.0)
- sync-ssh-access (v1.3.0)
- update-server (v1.4.0)
- sync-kuma-notifications (v1.5.0)
- backup (v1.6.0)
- restore + restore-dest-import (v1.8.0)
- deploy-traefik (v1.9.0)

Not migrated (intentional):
- restore-source-export — pulls restic directly from B2 on the runner,
  no SSH
- provision-server — bootstrap workflow, runs on a fresh host before
  it joins the tailnet; the public-IP path stays in for break-glass

Backwards-compatible. Callers without ts_oauth_* inputs keep public-IP
SSH behavior.

---

## [1.8.0] - 2026-05-23

### Added

Restore-family composite actions gain the same three optional Tailnet
inputs (`ts_oauth_client_id`, `ts_oauth_secret`, `ts_tag`):

- `restore` — single-app restore. SSHes to one server. Tailnet path
  added.
- `restore-dest-import` — destination-side of the cross-server restore.
  SSHes to the dest server. Tailnet path added.

**Not changed:** `restore-source-export` does not SSH (it pulls restic
snapshots directly from B2 on the runner, encrypts, uploads as
artifact). No Tailnet step needed and none added — the source-side
handoff path stays pure-internet → B2.

Backwards-compatible across both actions.

---

## [1.7.0] - 2026-05-23

### Fixed

`deploy-traefik` composite action: `docker compose up -d` is now run
idempotently so a no-op deploy doesn't trigger a routine container
recreate and a small downtime window. See #12 for the implementation
detail and motivation.

Backwards-compatible.

---

## [1.6.0] - 2026-05-23

### Added

`backup` composite action gains the same three optional Tailnet inputs
(`ts_oauth_client_id`, `ts_oauth_secret`, `ts_tag`). When provided, the
runner joins the tailnet ephemerally before the rsync + SSH-driven
restic backup, verify, and (optional) staging-sync steps. The
backup.py / verify_backup.py / restore.py invocations on the server
are unchanged — only the network path differs. Backwards-compatible.

---

## [1.5.0] - 2026-05-23

### Added

`sync-kuma-notifications` composite action gains the same three
optional Tailnet inputs (`ts_oauth_client_id`, `ts_oauth_secret`,
`ts_tag`). When provided, the runner joins the tailnet ephemerally
before opening the SSH tunnel into the Kuma server. The port-forward
mechanism is unchanged — `ssh -fNL` works identically over a tailnet
hop. Backwards-compatible.

---

## [1.4.0] - 2026-05-23

### Added

`update-server` composite action gains the same three optional Tailnet
inputs. The action uses `appleboy/ssh-action` for the actual remote
execution, which connects to whatever host string is provided — so
the path swap is transparent. Backwards-compatible.

---

## [1.3.0] - 2026-05-23

### Added

`sync-ssh-access` composite action gains the same three optional
Tailnet inputs as janitor (v1.1.0) and maintenance (v1.2.0). The
key-sync flow itself (`scp` + remote `bash` block) is unchanged; only
the network path differs when the Tailnet inputs are provided.
Backwards-compatible.

---

## [1.2.0] - 2026-05-23

### Added

`maintenance` composite action gains the same three optional Tailnet
inputs as janitor (v1.1.0):

- `ts_oauth_client_id`
- `ts_oauth_secret`
- `ts_tag` (default `tag:ci-deploy`)

When provided, the runner joins the tailnet ephemerally before any SSH
step, and `ssh_host` is expected to be a Tailnet hostname (or IP).
When empty, behavior is unchanged — public-IP SSH continues to work.

Reboot/post-reboot SSH-reconnect behaviour is unaffected: the
ephemeral tailnet node stays up for the lifetime of the workflow job;
when the target server's `tailscaled` comes back after reboot, the
existing wait-for-host SSH loop reconnects via the tailnet route
without any additional handling.

Backwards-compatible. Existing callers see no change.

---

## [1.1.0] - 2026-05-23

### Added

`janitor` composite action gains three optional inputs that let the
runner join the tailnet ephemerally via OIDC before SSHing into the
target:

- `ts_oauth_client_id` — Tailscale OAuth client ID
- `ts_oauth_secret` — Tailscale OAuth client secret
- `ts_tag` — tailnet tag for the ephemeral node (default `tag:ci-deploy`)

When both `ts_oauth_client_id` and `ts_oauth_secret` are provided, the
action runs `tailscale/github-action@v3` before any SSH step. The caller
is then expected to pass a Tailnet hostname (or IP) as `ssh_host`
instead of a public IP. When the two inputs are empty (the default),
the action falls back to the previous public-IP SSH path unchanged —
**backwards-compatible**, no migration required for current callers.

This is the first composite action to support the Tailnet path. The
remaining SSH-using actions (`backup`, `deploy-app`, `deploy-traefik`,
`maintenance`, `provision-server`, `restore`, `restore-cross-server`,
`sync-ssh-access`, `sync-kuma-notifications`, `register-kuma-monitors`,
`update-server`) will gain the same opt-in inputs in subsequent v1.x
releases.

### Notes

- `tailscale/github-action@v3` is pinned to the floating tag with a
  `# TODO S33: SHA-pin via Renovate` comment, consistent with the
  existing pattern for other third-party actions in this repo.
- Pre-requisites for callers wanting to use the Tailnet path: a
  Tailscale OAuth client with `Auth Keys: Write` scope restricted to
  `tag:ci-deploy`, and a tailnet ACL that authorises `tag:ci-deploy`
  to reach the server tags on port 22.

---

## [1.0.0] - 2026-05-22

First disciplined SemVer release. Snapshots all composite actions at
their current state, including the two recently merged improvements
that were not yet in the older `v1` floating tag (see Notes below).

### Added
- `terraform-plan` and `terraform-apply` accept a new opt-in
  `cloudflare_access_api_token` input, wired through as
  `TF_VAR_cloudflare_access_api_token`. Lets Terraform modules manage
  Cloudflare Zero Trust Access resources with a token that's separate
  from the DNS/Tunnel one. Backwards-compatible: callers that do not
  set the input continue to work unchanged.

### Fixed
- `deploy-traefik` runs `docker compose down --remove-orphans` before
  `up` to kill stale hash-prefixed orphan containers. Prevents the
  container-name conflict that locked Traefik out during parallel
  deploy runs.

### Notes
- The older floating `v1` tag (pointing at the 2026-05-19 state) is
  outdated and **does not** contain the two changes above. Consumers
  pinned to `@v1` should migrate to `@v1.0.0` or wait for `v1` to be
  advanced (see migration note below).

### Migration

For consumers currently on `@main` or `@<commit-sha>`:

```diff
- uses: bigler-webapps/workflow-templates/.github/actions/deploy-traefik@main
+ uses: bigler-webapps/workflow-templates/.github/actions/deploy-traefik@v1.0.0
```

For consumers currently on `@v1` (the floating tag from 2026-05-19):

```diff
- uses: bigler-webapps/workflow-templates/.github/actions/deploy-traefik@v1
+ uses: bigler-webapps/workflow-templates/.github/actions/deploy-traefik@v1.0.0
```

The floating `v1` tag may be advanced to `v1.0.0` at a later point so
that consumers on `@v1` automatically pick up the current state without
re-pinning. That advancement will be announced explicitly.

---

## [v1] - 2026-05-19

Pre-SemVer floating tag. Captured the repository state when the
`staging-health` reusable workflow landed. Not maintained as a separate
branch — superseded by `v1.0.0`.

This tag is kept in place for any consumer that pinned to it explicitly,
but should not be used for new caller workflows.
