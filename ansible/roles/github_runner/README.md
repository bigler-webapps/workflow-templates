# GitHub runner role profiles

`github_runner_profile: ci` remains the default. WM-RT-30 adds exact routine CLI
selection and verification to that CI profile and disables Claude auto-update
in its service. The JIT template remains unchanged. No WFT-CI-43 hardening is implemented: the operator
dropped that WO on 2026-10-19. Base-image freshness remains WFT-CI-45 work.

`github_runner_sudo_narrowed: false` preserves the historical sudoers file
byte-for-byte. On a runner set to `true`, `github_runner_sudo_commands` renders
the exact sudo command allowlist instead. The role rejects shell, interpreter,
editor, file-manipulation, environment, Tailscale, `ALL`, and wildcard entries.

`operations` is an opt-in profile for the isolated `ops` inventory host in the
`operations` group, outside `runners`. Set both slot counts to integer 1. The role
installs its distro packages (`github_runner_operations_packages`: Git, SSH, rsync,
Python, curl, jq and the certificate/timezone and runtime-library packages) with
`state: present` from the Ubuntu archive; it adds no repository and no key, and an apt
preference (`/etc/apt/preferences.d/gh-operations-archive-only.pref`, priority -1 for
exactly these package names) denies the other origin the host carries, the Tailscale
repository (`github_runner_operations_denied_apt_origins`). There are no exact version pins: the archive keeps only the
newest version, so an exact pin breaks on the next Ubuntu security update. Only the
allowlisted names are accepted; the list cannot add Docker, Node/npm or arbitrary
tools. Other deployment clients need a reviewed toolchain change under WFT-CI-45.
Every run records what is actually installed: the versions are printed and written to
the root-owned `package-manifest.txt` in the operations base directory (evidence, not
a pin; the write is skipped under `--check`). The separate runner archive is pinned at
2.339.1 and its SHA256; CI's existing runner pin is unaffected. The role refuses
provisioning an active slot; use the separately approved drain/recovery lifecycle first.

The protected download cache has one fixed `runner.tar.gz` path. A new verified
pin replaces that file instead of accumulating a versioned archive on every
upgrade; extraction consumes the same fixed path. Repeated provisioning can
reuse its checksum-verified content.

The fixed users are `gh-operations`, `gh-runner-issuer` and
`gh-operations-poller`. The profile installs no App key, Docker access, sudo,
Node/npm package manager or AI CLI. GitHub's bundled action runtimes in
`externals` remain necessary for JavaScript Actions. Their files, the runner
binaries, launcher and unit are root-owned. The issuer and poller have separate
0700 state directories and are not activated by this role.

The unit creates a fresh service-private tmpfs for writable JIT configuration,
home, work, temporary files and `_diag`, capped at 256 MiB by default and 32768
inodes. Separate `/tmp`, `/var/tmp` and private `/dev/shm` mounts are capped at
16 MiB each. Devices are private; the whole job service has a 1 GiB cgroup
memory limit and no swap allowance. All
these mounts disappear when the service stops, including forced termination.
Read-only bind mounts expose root-owned `bin` and `externals` inside the writable
runner root. Jobs cannot replace those mount points or mutate their files;
there is no job-owned executable copy. An empty capability set and
`NoNewPrivileges` prevent the job from remounting them. `RuntimeMaxSec` is at
most one hour. Successful one-job exits do not consume a startup quota;
restart attempts wait 30 seconds, with registration rate/capacity controlled by
the separate issuer policy. Persistent local stdout/stderr is disabled; runner diagnostics
share the tmpfs cap. These limits bound storage, not measured host suitability:
representative deployment/remote-backup memory and recovery proofs remain due.

The operations service defaults to disabled and stopped. Activation requires
three run-time `-e` JSON boolean statements: operator approval, containment
verified after re-reading P2b and confirming the W2 credentials directory
placement, and the issuer client verified statement, plus the known client
SHA256 pin. These inputs are not committed inventory; committed defaults cannot
satisfy the gate. A separately approved `github_runner_operations_drain_approved: true`
stops a running slot before provisioning; without it, a running slot is refused.
Before enabling or starting the unit, the role checks that `ops-runner-issuer.socket`
is active, then checks the root-owned regular issuer client against its pinned
digest, then checks that the pinned runner archive is unpacked. The launcher
checks the client digest again before executing it.

The unit uses `Restart=always`, so after each ephemeral job exits it registers
again through the issuer for the next one, subject to the issuer's one-slot
capacity and GitHub's removal of the prior runner registration. The issuer's
absence-based release remains the recovery path for stale or uncertain slot
reservations; operators do not edit issuer state manually.
That client must be root-owned, group `gh-operations`, mode 0750, in root-owned
non-writable, non-symlink ancestors. The launcher checks every ancestor through
the root directory before executing the client. The group permits the unprivileged runner to execute
this credential-free client; the issuer's keys and policy remain isolated under
its separate identity. The role does not install or implement this client.

The fixed request is `issue-runner-jit --repository
bigler-webapps-ops/webapp-operations --runner-name ops-slot-1 --labels
self-hosted,ops-deploy`. The launcher passes this label string literally, not
from inventory. WM-SEC-18's issuer must refuse any request whose label set is
not exactly `self-hosted,ops-deploy`; it must also authenticate the fixed
caller, enforce repository, group, single-slot capacity and one-use lifetime
server-side, and emit one encoded JIT configuration on stdout. Its `.runner` settings must encode
`ephemeral=true`, `disableUpdate=true` and `workFolder=work`; job code must not
select these values. Failure diagnostics must contain no credentials. The
launcher checks the client file and digest, decodes only the known JIT files
from stdin into exclusive 0600 files, and checks the ephemeral/no-update/local
work-folder settings before invoking `Runner.Listener run`. Credential-bearing
JIT data never enters the runner's process arguments. Short-lived configuration
is beside `bin` in the private tmpfs, as required by the runner's path selection.
The launcher never invokes `config.sh --jitconfig` or enables self-update. Jobs
share the runner UID and can read that one-job runtime state; this is not a
sandbox for hostile jobs. Trusted repository policy and issuer/revocation
boundaries remain mandatory.

The layout follows the pinned upstream [JIT run implementation](https://github.com/actions/runner/blob/v2.338.0/src/Runner.Listener/Runner.cs)
and [root/configuration path selection](https://github.com/actions/runner/blob/v2.338.0/src/Runner.Common/HostContext.cs).
The unit uses documented [systemd filesystem isolation](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html).
Offline tests execute real Ansible assertions/routing with every host-mutating
module replaced by an instrumented debug action, and a fake local JIT client
and runtime exercise the real shell launcher. They do not prove actual systemd
mounts, registration, target package compatibility, API policy or live isolation.

This is inactive shared-role source only. Its collection release/consumer pin,
WM provisioning play, verified host access and OS manifest, issuer/client,
GitHub group exclusion, trusted-source protections, deployments, monitoring and
recovery remain separate work and gates. No host, registration or credential
is activated by publishing this role. The selector rejects the CI profile before
either profile task runs when the target is `ops` or belongs to the `operations`
inventory group; the default CI profile remains available to ordinary CI hosts.
This source correction remains unadopted until the exact published source pin is
tested separately, and it does not satisfy any activation gate.

The CI profile reads the exact Claude Code package/version and Node.js major
from `files/routine-cli.json`. It rejects inventory drift before provisioning,
installs the pinned package when the exact installed version differs, and
checks the executable's reported version. Node.js 22 is installed before the
package; the CI service sets `DISABLE_AUTOUPDATER=1`. Codex selection and its
optional pinned installation remain independent.

The reusable routine CLI preflight is available at
`.github/actions/check-routine-cli`. Consumers must reference a released,
versioned workflow-templates revision and adopt the action only after the
runner has been provisioned with the same role manifest. The action reads the
manifest and helper from its own checkout, runs `claude --version`, and sets
`DISABLE_AUTOUPDATER=1` for later job steps. It does not install tools or
authenticate. Existing routine callers remain unchanged until that staged
adoption is authorized.

## Issuer mode (WM-SEC-18 C2)

`github_runner_jit_broker: local` (default) keeps `jit-config.sh` with the GitHub App key on the host.
`issuer` removes every GitHub credential from the CI host: `jit-config.sh` is replaced by a thin wrapper
(same drain-marker wait) that calls `ci-issue-jit`, a standard-library client that signs one request for the
slot (`wm-sec18-ci-jit-v1` HMAC) and asks the CI runner issuer on the ops tailnet address. The issuer decides
name, group and labels from its own policy; this host cannot choose them. `app.pem` is removed.

The switch is deliberately explicit: `github_runner_issuer_ready: true` (set only after the issuer is active
and a canary passed), `github_runner_issuer_host` (IP literal), `github_runner_issuer_port`,
`github_runner_issuer_caller` and `github_runner_issuer_key` (sync-secrets, 32 to 128 printable characters).
With the issuer unreachable every slot stops registering, so flip it inside the transition window only.

In issuer mode the drain controller has no `--deregister-if-idle` (decision R3): `begin` restarts slots
without a worker (which ends the listener, so the runner goes offline at GitHub and cannot be handed a job)
and `status` counts a live `Runner.Worker` or `Runner.Listener` (or unreadable process metadata) as busy.
Throughput: a slot is freed only 60 s after its request (R1), so after a short job the slot answers
`slot_unavailable` and systemd retries every few seconds until then; the local broker re-registered at once.
Residual: a job handed to a listener in the instant before the restart can be lost, as before. A slot
restarted by a drain before its runner took a job leaves an unused runner registered (offline) at GitHub;
the issuer frees that slot only when GitHub has removed the runner (R1 is absence-only), so after a drain
the slot can answer `slot_unavailable` until then.

## CI slot isolation and release routing (WFT-CI-71)

Set `github_runner_slot_isolation: true` in issuer mode to run each active slot as `gh-runner-slot<N>`.
Each account has its own primary group and a locked password, with no supplementary groups or
role-managed sudo grants. The role removes the old shared account's supplementary groups and sudoers
drop-in. Drain the host before switching layouts. The role moves the prior runner tree into the root-only
`/opt/gh-runner-archive` and installs from the verified distribution. Changing accounts cannot undo
changes already made by jobs that ran with root-equivalent privileges.

The slot units run with `UMask=0022`, so a checkout has the same file modes as on the shared layout (an image stage
that `COPY`s files without `--chown` keeps their mode and its non-root user must be able to read them). A checkout
kept in an existing workspace keeps its old modes, so `github_runner_slot_tree_revision` is part of the marker each
slot tree is installed under: raising it replaces every slot tree once, during a drained apply, and moves the old
tree with its `_work` into the archive.

The base, runner distribution, slot binaries, unit template, brokers and `issuer.json` belong to root.
Each slot root grants writes only to its own group. The sticky bit protects the root-owned runner
entries while allowing the runner to write its workspace, diagnostics and GitHub credentials. The unit
uses `NoNewPrivileges=true` and a per-slot `PrivateTmp`, with the default `/proc` view: the Actions runner
reads `/proc/1/cgroup` when it creates a job's container network, and `ProtectProc=invisible` (also with a
bind of that file) made every job with a service or job container fail at "Initialize containers". The JIT
token is delivered through a private temp file and the runner's environment input so that it stays out of
the process command line. Different UIDs protect process environments; jobs can read the command lines of
every host process, other slots' and root's included, so no secret may be passed on a command line. The Docker CLI shim also defaults `DOCKER_HOST` to the slot's own socket when a script passes a
minimal environment (the release build does).

Each account has a lingering systemd user manager and a rootless Docker daemon. The runner sets
`DOCKER_HOST=unix:///run/user/<uid>/docker.sock`. The Docker CLI shim routes the Actions job container's
automatic socket mount to the same daemon. Compose and Actions service containers also use that daemon.
The account's Docker data and build cache live under `/var/lib/gh-runner-slots/gh-runner-slot<N>/docker`.

Published container ports (`-p 5432`, `-p 127.0.0.1::8000`) are bound by each daemon's RootlessKit in the one host
network namespace. So that two slots never pick the same random port, every slot daemon allocates from its own
range, slot N: `10000+(N-1)*4000` to `+3999` (slots 1-5, 10000-29999, below the host's ephemeral range 32768-60999).
A root-owned wrapper (`<base>/dockerd-bin/dockerd`, first on the daemon's PATH) writes the range to
`net.ipv4.ip_local_port_range` and then execs `/usr/bin/dockerd`. It runs inside RootlessKit's user namespace, where
the process is uid 0, so it takes the slot from the host uid that namespace root maps to (`/proc/self/uid_map`, then
the account name) and refuses to start for anything that is not `gh-runner-slot1`-`5`. dockerd reads the range at
start, and only inside RootlessKit's own namespace may a slot user write it, so the unit sets
`DOCKERD_ROOTLESS_ROOTLESSKIT_DETACH_NETNS=false` (the upstream default `true` keeps dockerd in the host namespace
and the write fails with EACCES). Consequences, measured on `netcup-runner-1` with a throwaway daemon of the same
configuration: a published port is reachable from a `--network host` job container at `127.0.0.1:<port>` and from
the host; a `postgres` pull took 26.6 s instead of 23.7 s (about 12% slower); `--network host` now means the slot's
own network namespace, not the host's, so a job no longer reaches host loopback services; and the range also bounds
the outbound source ports of everything in that namespace (4000 per slot). Do not run other listeners in
10000-29999 on a runner host. A changed wrapper restarts every slot daemon, so apply only while no job runs.
The role checks that the slot cannot write to the rootful socket and that its own daemon reports
rootless mode with the systemd cgroup v2 driver. Registry and production network access depend on the
host's separate credential and network policy. A job can use credentials available in its own slot.

The Ubuntu host needs cgroup v2, systemd controller delegation, user namespaces, and disjoint
subordinate UID and GID ranges. This role installs Docker CE's rootless extras, `uidmap`,
`dbus-user-session`, `slirp4netns` and `fuse-overlayfs`, and enables `kernel.unprivileged_userns_clone`
where present. Where AppArmor restricts unprivileged user namespaces (Ubuntu 24.04), the role installs
a profile that allows `userns` for `/usr/bin/rootlesskit` only, and checks every prerequisite
(`slot-prereq.yml`) before the layout changes. The daemon chooses the
storage driver available for the local filesystem. Docker documents kernel 5.11+ for `overlay2` and
4.18+ for `fuse-overlayfs`. Published host ports below 1024 require separate configuration. This role
leaves the host's privileged port threshold in place.
[Docker rootless prerequisites and limitations](https://docs.docker.com/engine/security/rootless/troubleshoot/)

Set `github_runner_release_slot: 5` on the five-slot host and supply
`github_runner_release_issuer_caller` and `github_runner_release_issuer_key` through inventory and
sync-secrets. The release caller and key must differ from the CI caller and key. The issuer owns the
routing policy. With isolation or a release slot enabled the role checks these effective labels.
`github_runner_slot_extra_labels` can describe the layout explicitly. An empty mapping uses the defaults.

| Slots | Labels |
| --- | --- |
| 1 and 2 | `self-hosted`, `netcup-ci`, `netcup`, `netcup-bulk`, `netcup-heavy-bulk` |
| 3 and 4 | `self-hosted`, `netcup-ci`, `netcup`, `netcup-heavy` |
| 5 | `self-hosted`, `netcup-deploy` |

Production builds have their own label, `netcup-production`, in one of two layouts. With
`github_runner_production_slot: 6` (six isolated slots) slot 6 carries it and nothing else, and root resets
that slot's account before every registration. With `github_runner_production_slot: 0` slot 5 carries it next
to `netcup-deploy`, and slot 6 is retired (`github_runner_retired_slots: [6]`, five slots). Any other placement
is refused, and the issuer policy has to name the same layout. A switch restarts slot 5 so that it registers
with its new labels; apps keep their `runs-on` labels.

In isolation mode each slot reads a mode `0600` key file behind a root-owned directory accessible only
to its group. CI slots receive the CI key and the release slot receives the release key. The client
selects the caller and key path using the slot number in the validated runner name.

To roll back execution isolation, drain the host, set `github_runner_slot_isolation: false` and, because the
release key then sits in the shared file, `github_runner_release_slot_exposure_acknowledged: true`; the
role refuses a release slot on the shared layout otherwise. Then apply.
The shared `github_runner_user` rejoins the `docker` group and uses system Docker. The apply stops the
isolated user managers, disables lingering, removes the isolated key files and restores one shared
`issuer.key`. Keep the release slot, labels and release caller configured. With a release slot the
shared file contains both caller keys, so jobs under the shared account can read both. The locked slot
accounts and subordinate IDs are retained so Docker stores can be reused. Set
`github_runner_slot_isolation_purge_data: true` during rollback to delete the isolated home directories
and their Docker stores explicitly. The root-only archive retains prior runner workspaces separately;
an apply removes archived trees older than `github_runner_archive_retention_days` (default 14).

Operational cautions:

- Rollback with a release slot leaves both caller keys in one file readable by the shared account, so
  CI job code can read the release key. Treat that state as transient and rotate the release caller key
  (new Proton value, issuer and host) before isolation is switched on again.
- The switch to isolation removes every container left on the shared Docker daemon, so none outlives the
  change with its former access. Jobs that ran under the shared account could already have changed the
  host (sudoers, systemd units, authorized_keys, setuid files). Compare the host against its known
  baseline before the release key is delivered for the first time.
- Drain the host for every apply on an isolated layout, not only for the switch: a changed unit template
  or issuer configuration restarts every active slot, which ends a job still running after the stop timeout.
- The switch removes all containers on the host's rootful Docker daemon, not only runner leftovers, and the
  AppArmor profile lets any local user run `rootlesskit` with a user namespace (root controls its
  `local/` override).
- `/proc` is not hidden between slots on the host; separate UIDs are the boundary. Kernel unprivileged
  user namespaces are an accepted exposure of rootless Docker.
- An apply with isolation or a release slot expects the release key to be supplied; `--check` runs skip
  only what depends on files an earlier apply creates.
