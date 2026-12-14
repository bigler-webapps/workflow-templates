# workflow-templates

Shared building blocks of the bigler-webapps infrastructure: the reusable CI workflows that application repositories
call, the composite actions behind release publishing and Terraform, the Ansible collection that configures servers,
and the release contract between an application's build and the deploy chain.

The repository is public. Its trunk is `main`. The overall architecture is described in
[ARCHITECTURE.md of webapp-management](https://github.com/bigler-webapps/webapp-management/blob/main/ARCHITECTURE.md).

## Versioning and pinning

Releases are tagged `vMAJOR.MINOR.PATCH` and follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html). The
current stable tag and every change are in [CHANGELOG.md](CHANGELOG.md). A major bump signals a breaking change that
callers must adapt to; a removed action or workflow is announced in the changelog and stays available at the tag
before its removal.

- **Workflows and actions:** a caller pins a tag in `uses:`, for example
  `bigler-webapps/workflow-templates/.github/workflows/app-ci.yml@vX.Y.Z`. `main` may contain unreleased, breaking
  changes and is not a pin target.
- **Ansible collection:** consumers install it from the `ansible/` folder at a full commit SHA, not at a tag.
- **Workflows here are `workflow_call` only.** None has a trigger of its own, so nothing runs from this repository
  by itself.

## Contents

| Path | What it holds |
|---|---|
| `.github/workflows/app-ci.yml` | The shared application CI: input validation, backend, image build, security, frontend and end-to-end jobs, each switched by inputs |
| `.github/workflows/staging-health.yml` | The pre-promotion health check against staging |
| `.github/actions/publish-backend-image` | Builds or tags the backend image and publishes its immutable tag to the registry |
| `.github/actions/publish-static-release` | Packages built static assets and publishes a run-bound release manifest |
| `.github/actions/terraform-plan`, `terraform-apply` | Terraform plan and apply steps used by the infrastructure repository |
| `.github/actions/tailnet-connect` | Ensures a runner is connected to the private network under its own restricted identity |
| `.github/actions/register-kuma-monitors`, `sync-kuma-notifications` | Idempotent registration of monitors and notification channels in the monitoring service |
| `.github/actions/restic-check-local`, `check-routine-cli` | A restic repository check and a pinned-CLI check for the scheduled routines |
| `.github/actions/backup`, `deploy-app`, `deploy-traefik`, `janitor` | Earlier hosted-job actions, kept for callers pinned to an older tag; the infrastructure's own workflows no longer call them |
| `ansible/` | The collection `biglerconsult.infra`: roles `base`, `docker`, `deploy_user`, `ufw`, `fail2ban`, `tailscale`, `tailscale_mgmt`, `github_runner`, `runner_tailnet_binding`, `runner_tailnet_firewall`, `loki`, `promtail` (see [ansible/README.md](ansible/README.md)) |
| `docs/` | The [release contract](docs/release-deployment-contract.md) between an application's build and the deploy chain, plus the contracts for the prebuilt-target deploy entry, executor and transport, static releases and the routine CLI |
| `toolchains/` | Pinned requirement files and the toolchain manifest of the deploy tooling |
| `scripts/` | Helper scripts used by the actions |

## Release contract

An application publishes a release by calling `publish-backend-image` and, for static front ends,
`publish-static-release` from its own release workflow. The manifest they produce follows
[docs/release-deployment-contract.md](docs/release-deployment-contract.md); the deploy chain verifies it before it
acts. Application authors read that document, not the action sources.

## Development

Work is tracked in [WORK_ORDERS.md](WORK_ORDERS.md) with the `WFT-*` prefix. Tests sit beside the code (`.github/scripts`,
`scripts/tests`, the role `tests` folders). Consumers move to a change through a tag and a changelog entry.
