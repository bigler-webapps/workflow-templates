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
2.338.2 and its SHA256; CI's existing runner pin is unaffected. The role refuses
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
the slot can answer `slot_unavailable` until then. The jobs run
as the same account that reads `issuer.key`, so the key is exposed to job code on this host; the issuer's
per-slot caller binding and capacity are the limit.
