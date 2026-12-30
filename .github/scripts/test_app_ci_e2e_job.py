"""Structural tests for app-ci's optional E2E job (WFT-CI-30).

Run with: python .github/scripts/test_app_ci_e2e_job.py

The workflow is intentionally inspected as live YAML text: GitHub expressions
make a generic YAML parser a poor fit here, and this matches the neighboring
app-ci structural tests.
"""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = (ROOT / ".github/workflows/app-ci.yml").read_text(encoding="utf-8")
SPESIX_CI_PATH = ROOT.parent / "spesix/.github/workflows/ci.yml"
INPUTS_BLOCK = CI_WORKFLOW.split("workflow_call:\n    inputs:\n", 1)[1].split(
    "\n    secrets:\n", 1
)[0]
VALIDATE_JOB = CI_WORKFLOW.split("\n  validate-inputs:\n", 1)[1].split(
    "\n  backend:\n", 1
)[0]
E2E_JOB = CI_WORKFLOW.split("\n  e2e:\n", 1)[1]
GIT_BASH = Path("C:/Program Files/Git/bin/bash.exe")
CAPTURE_BASH = str(GIT_BASH) if sys.platform == "win32" and GIT_BASH.is_file() else shutil.which("bash")


def step_body(job, name):
    match = re.search(
        rf"^      - name: {re.escape(name)}\n(?P<body>.*?)(?=^      - name:|\Z)",
        job,
        re.MULTILINE | re.DOTALL,
    )
    if match is None:
        raise AssertionError(f"step not found: {name}")
    return match.group("body")


def shell_body(step):
    match = re.search(
        r"^        run: \|\n(?P<run>(?:^          .*\n|^\n)*)",
        step,
        re.MULTILINE,
    )
    if match is None:
        raise AssertionError("step does not have a literal run block")
    return "\n".join(line[10:] if line.startswith("          ") else "" for line in match.group("run").splitlines()) + "\n"


def mail_copy_step_is_guarded(job):
    step = step_body(job, "Copy E2E mail files for failed specs")
    condition = next((line for line in step.splitlines() if line.strip().startswith("if:")), "")
    run = shell_body(step).splitlines()
    # The wording of the diagnostic is free; the `:?` expansion on this variable is the guard.
    refusal = next((line for line in run if line.startswith(': "${E2E_MAIL_HOST_DIR:?')), None)
    mkdir = "mkdir -p test-results/e2e-mail"
    return (
        "inputs.e2e-mail-dir" in condition
        and "env.E2E_MAIL_HOST_DIR != ''" in condition
        and "failure() || steps.quarantine.outputs.had_failure == 'true'" in condition
        and len(run) >= 3
        and run[0] == "set -euo pipefail"
        and refusal in run
        and mkdir in run
        and run.index(refusal) < run.index(mkdir)
    )


class WftCi40GitMountTests(unittest.TestCase):
    def test_every_playwright_container_mounts_git_read_only(self):
        runs = re.findall(
            r'docker run(?P<command>.*?)(?=\n\s+"\$\{\{ inputs\.e2e-playwright-image \}\}")',
            E2E_JOB,
            re.DOTALL,
        )
        self.assertEqual(len(runs), 5, "expected the five Playwright/capture docker runs")
        for index, command in enumerate(runs, start=1):
            with self.subTest(docker_run=index):
                workspace_mount = re.search(
                    r'-v "\$\{\{ github\.workspace \}\}:/workspace"', command
                )
                self.assertIsNotNone(workspace_mount, command)
                read_only_git_mount = '-v "${{ github.workspace }}/.git:/workspace/.git:ro"'
                self.assertIn(read_only_git_mount, command)
                # the read-only overlay must come AFTER the workspace mount, or it is shadowed
                self.assertLess(command.index(workspace_mount.group(0)), command.index(read_only_git_mount), command)


class WftCi49NetworkNamespaceTests(unittest.TestCase):
    @staticmethod
    def _docker_run_options(step):
        return re.findall(
            r'docker run(?P<command>.*?)(?=\n\s+"\$\{\{ inputs\.e2e-playwright-image \}\}")',
            step,
            re.DOTALL,
        )

    def _assert_app_facing_runs_use_app_namespace(self, job):
        for name in (
            "Playwright specs",
            "Playwright quarantine specs",
            "Capture E2E screens and report",
        ):
            runs = self._docker_run_options(step_body(job, name))
            expected_runs = 2 if name == "Capture E2E screens and report" else 1
            self.assertEqual(len(runs), expected_runs, f"unexpected Docker run count in {name}")
            app_runs = [run for run in runs if "PLAYWRIGHT_BASE_URL" in run]
            self.assertEqual(len(app_runs), 1, f"expected one app-facing Playwright run in {name}")
            run = app_runs[0]
            self.assertIn('--network container:"$E2E_APP_CONTAINER"', run, name)
            self.assertIn('-e PLAYWRIGHT_BASE_URL="http://127.0.0.1:8000"', run, name)
            self.assertNotIn("--network host", run, name)
            self.assertNotIn("$APP_PORT", run, name)

    def test_app_facing_playwright_runs_join_the_app_network_namespace(self):
        self._assert_app_facing_runs_use_app_namespace(E2E_JOB)

        # Playwright specs uses this same run site in both fail-fast and
        # collect-failures modes; the functional collection tests drive the latter.
        specs = step_body(E2E_JOB, "Playwright specs")
        self.assertIn("inputs.e2e-collect-spec-failures", specs)
        self.assertIn("if docker run", specs)

        install = step_body(E2E_JOB, "Install Playwright dependencies")
        self.assertIn("--network host", install)
        self.assertNotIn("PLAYWRIGHT_BASE_URL", install)

        capture = step_body(E2E_JOB, "Capture E2E screens and report")
        capture_runs = self._docker_run_options(capture)
        manifest_runs = [run for run in capture_runs if "PLAYWRIGHT_BASE_URL" not in run]
        self.assertEqual(len(capture_runs), 2, "capture must keep manifest enumeration and cell execution separate")
        self.assertEqual(len(manifest_runs), 1)
        self.assertIn("--network host", manifest_runs[0])
        self.assertIn("node -e", capture)

    def test_assertion_fails_if_an_app_run_reverts_to_host_networking(self):
        quarantine = step_body(E2E_JOB, "Playwright quarantine specs")
        mutated_quarantine = quarantine.replace(
            '--network container:"$E2E_APP_CONTAINER"',
            "--network host",
            1,
        )
        self.assertNotEqual(mutated_quarantine, quarantine, "fixture setup did not match quarantine network")
        mutated_job = E2E_JOB.replace(quarantine, mutated_quarantine, 1)
        with self.assertRaises(AssertionError):
            self._assert_app_facing_runs_use_app_namespace(mutated_job)


class WftCi30StructuralTests(unittest.TestCase):
    def test_e2e_inputs_have_required_types_and_defaults(self):
        expected = {
            "run-e2e": ("boolean", "false"),
            "e2e-settings-module": ("string", "''"),
            "e2e-seed-command": ("string", "''"),
            "e2e-playwright-image": ("string", "''"),
            "e2e-capture-command": ("string", "'node tests/capture/capture.js'"),
            "e2e-capture-output-path": ("string", "'tests/capture/output'"),
            "e2e-capture-gate": ("boolean", "false"),
            "e2e-collect-spec-failures": ("boolean", "false"),
            "e2e-spec-files": ("string", "''"),
            "e2e-mail-dir": ("boolean", "false"),
        }
        for name, (input_type, default) in expected.items():
            match = re.search(
                rf"^      {re.escape(name)}:\n(?:.*\n)*?        type: (?P<type>\S+)\n(?:.*\n)*?        default: (?P<default>\S.*)$",
                INPUTS_BLOCK,
                re.MULTILINE,
            )
            self.assertIsNotNone(match, f"missing input: {name}")
            assert match is not None
            self.assertEqual(match.group("type"), input_type)
            self.assertEqual(match.group("default"), default)

    def test_run_e2e_is_off_by_default(self):
        self.assertRegex(INPUTS_BLOCK, r"      run-e2e:\n        type: boolean\n        default: false\n")

    def test_assertion_fails_if_run_e2e_defaults_true(self):
        mutated = CI_WORKFLOW.replace(
            "      run-e2e:\n        type: boolean\n        default: false",
            "      run-e2e:\n        type: boolean\n        default: true",
            1,
        )
        self.assertNotEqual(mutated, CI_WORKFLOW, "fixture setup did not match live input")
        self.assertNotRegex(mutated, r"      run-e2e:\n        type: boolean\n        default: false\n")

    def test_validate_inputs_guard_requires_three_e2e_values(self):
        guard = step_body(VALIDATE_JOB, "run-e2e requires its own inputs")
        self.assertIn("if: ${{ inputs.run-e2e && (inputs.e2e-settings-module == '' || inputs.e2e-seed-command == '' || inputs.e2e-playwright-image == '') }}", guard)
        self.assertIn("exit 1", guard)

    def test_assertion_fails_if_e2e_guard_loses_a_required_input(self):
        mutated = VALIDATE_JOB.replace(
            "inputs.e2e-seed-command == '' || ",
            "",
            1,
        )
        self.assertNotEqual(mutated, VALIDATE_JOB, "fixture setup did not match live guard")
        guard = step_body(mutated, "run-e2e requires its own inputs")
        self.assertNotIn("inputs.e2e-seed-command == ''", guard)

    def test_job_is_opt_in_and_builds_full_image(self):
        self.assertIn("if: ${{ inputs.run-e2e }}", E2E_JOB)
        build = step_body(E2E_JOB, "Build full app image")
        self.assertNotIn("--target", build)
        self.assertIn("inputs.dockerfile", build)
        self.assertIn("inputs.build-context", build)
        self.assertIn("HRAM_ENGINE_READ_TOKEN", build)
        self.assertNotIn("--build-arg", build)
        self.assertNotRegex(build, r"(?i)licen[cs]e")

    def test_assertion_fails_if_full_build_is_replaced_by_target_build(self):
        build = step_body(E2E_JOB, "Build full app image")
        mutated = build.replace("DOCKER_BUILDKIT=1 docker build \\", "DOCKER_BUILDKIT=1 docker build --target backend_test \\", 1)
        self.assertNotEqual(mutated, build, "fixture setup did not match build command")
        self.assertIn("--target", mutated)

    def test_containers_and_network_are_unique_and_redis_uses_internal_port(self):
        # Each resource's OWN env-var assignment must carry both run.id and
        # run_attempt -- a bare "somewhere in the job" search (the pre-fix
        # version of this test) would still pass if any one of the five had
        # been given a static name, so long as another line happened to
        # mention github.run_id.
        for var in ("CI_IMAGE", "E2E_NETWORK", "E2E_DB_CONTAINER", "E2E_REDIS_CONTAINER", "E2E_APP_CONTAINER"):
            match = re.search(rf"^      {var}: \S+\$\{{\{{ github\.run_id \}}\}}-\$\{{\{{ github\.run_attempt \}}\}}$", E2E_JOB, re.MULTILINE)
            self.assertIsNotNone(match, f"{var} is not scoped by both github.run_id and github.run_attempt")
        app = step_body(E2E_JOB, "Start app")
        self.assertIn("-e REDIS_HOST=\"$E2E_REDIS_CONTAINER\"", app)
        self.assertIn("-e DB_PORT='5432'", app)
        self.assertIn("docker port \"$E2E_APP_CONTAINER\" 8000/tcp", app)
        self.assertNotIn("6379:", app)

    def test_assertion_fails_if_a_resource_name_loses_run_attempt_scoping(self):
        mutated = E2E_JOB.replace(
            "      E2E_DB_CONTAINER: ci-e2e-db-${{ github.run_id }}-${{ github.run_attempt }}",
            "      E2E_DB_CONTAINER: ci-e2e-db-${{ github.run_id }}",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live env block")
        match = re.search(r"^      E2E_DB_CONTAINER: \S+\$\{\{ github\.run_id \}\}-\$\{\{ github\.run_attempt \}\}$", mutated, re.MULTILINE)
        self.assertIsNone(match, "guard would not catch a resource name losing run_attempt scoping")

    def test_db_and_redis_have_health_checks_and_are_awaited_before_migrate(self):
        deps = step_body(E2E_JOB, "Create E2E network and dependencies")
        self.assertIn("--health-cmd='pg_isready -U test'", deps)
        self.assertIn("--health-cmd='redis-cli ping'", deps)
        self.assertIn('$(docker inspect --format \'{{.State.Health.Status}}\' "$container")', deps)
        self.assertIn('if [ "$status" = "healthy" ]', deps)
        # both containers must be in the wait loop, not just the DB
        self.assertIn('for container in "$E2E_DB_CONTAINER" "$E2E_REDIS_CONTAINER"', deps)

    def test_assertion_fails_if_redis_loses_its_health_check(self):
        mutated = E2E_JOB.replace("--health-cmd='redis-cli ping'", "", 1)
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live redis run command")
        deps = step_body(mutated, "Create E2E network and dependencies")
        self.assertNotIn("--health-cmd='redis-cli ping'", deps)

    def test_migrate_and_seed_step_runs_both_commands(self):
        step = step_body(E2E_JOB, "Migrate and seed E2E database")
        self.assertIn("python manage.py migrate --noinput", step)
        self.assertIn('python manage.py "${{ inputs.e2e-seed-command }}"', step)

    def test_assertion_fails_if_migrate_step_is_dropped(self):
        mutated = E2E_JOB.replace(
            '          docker exec "$E2E_APP_CONTAINER" python manage.py migrate --noinput\n',
            "",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live migrate line")
        step = step_body(mutated, "Migrate and seed E2E database")
        self.assertNotIn("python manage.py migrate --noinput", step)

    def test_capture_reads_manifest_cells_and_reseeds_before_each(self):
        # Cell IDs come from reading the plain manifest.json already in the
        # checkout (via node INSIDE the Playwright container, which has
        # Node -- the runner itself does not, unlike the frontend job), never
        # from hardcoding kerzenziehen's own cell names. Each cell gets its
        # own reseed via docker exec (same mechanism as the specs loop) before
        # the capture command runs with --routes=<cell-id>, and every capture
        # invocation carries E2E_RESEED=runner too.
        capture = step_body(E2E_JOB, "Capture E2E screens and report")
        self.assertIn("require('./tests/capture/manifest.json').screens.map(s=>s.id)", capture)
        self.assertIn('docker exec "$E2E_APP_CONTAINER" python manage.py "${{ inputs.e2e-seed-command }}"', capture)
        self.assertIn("-e E2E_RESEED=runner", capture)
        self.assertIn("${{ inputs.e2e-capture-command }} --routes=$cell", capture)
        self.assertIn('echo "::warning::E2E capture: no cells found in tests/capture/manifest.json."', capture)

    def test_assertion_fails_if_capture_stops_reseeding_per_cell(self):
        mutated = E2E_JOB.replace(
            'echo "::notice::reseeding before capture cell $cell"\n            docker exec "$E2E_APP_CONTAINER" python manage.py "${{ inputs.e2e-seed-command }}"\n',
            "",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live per-cell reseed line")
        capture = step_body(mutated, "Capture E2E screens and report")
        self.assertNotIn('docker exec "$E2E_APP_CONTAINER" python manage.py "${{ inputs.e2e-seed-command }}"', capture)

    def test_capture_distinguishes_enumeration_failure_from_genuinely_zero_cells(self):
        # Review finding: under `set +e`, a failed manifest-enumeration docker
        # run produces the SAME empty $CELLS as a manifest that genuinely has
        # zero cells -- silently misreporting a broken container/image as
        # "nothing to capture" instead of a real setup failure.
        capture = step_body(E2E_JOB, "Capture E2E screens and report")
        self.assertIn("cells_status=$?", capture)
        self.assertIn('if [ "$cells_status" -ne 0 ]; then', capture)
        self.assertIn('echo "::warning::E2E capture: manifest enumeration itself failed', capture)

    def test_assertion_fails_if_enumeration_failure_check_is_dropped(self):
        mutated = E2E_JOB.replace(
            'cells_status=$?\n          if [ "$cells_status" -ne 0 ]; then\n            echo "Capture evidence unavailable: manifest enumeration failed." >> "$GITHUB_STEP_SUMMARY"\n            cell="*"; capture_summary false || true\n            echo "::warning::E2E capture: manifest enumeration itself failed (exit $cells_status), not treated as zero cells."\n            if [ "${{ inputs.e2e-capture-gate }}" = "true" ]; then exit "$cells_status"; else exit 0; fi\n          fi\n',
            "",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live enumeration-failure check")
        capture = step_body(mutated, "Capture E2E screens and report")
        self.assertNotIn("cells_status=$?", capture)

    def test_capture_skips_a_cell_when_its_reseed_fails_rather_than_capturing_stale_data(self):
        # Review finding: under `set +e`, a failed reseed was silently ignored
        # and Playwright/capture proceeded against stale data anyway, with the
        # loop only ever recording the CAPTURE command's own exit code.
        capture = step_body(E2E_JOB, "Capture E2E screens and report")
        self.assertIn("reseed_status=$?", capture)
        self.assertIn('if [ "$reseed_status" -ne 0 ]; then', capture)
        self.assertIn("continue", capture)

    def test_assertion_fails_if_capture_stops_skipping_on_reseed_failure(self):
        mutated = E2E_JOB.replace(
            'reseed_status=$?\n            if [ "$reseed_status" -ne 0 ]; then\n              echo "::warning::reseed failed before capture cell $cell -- skipping this cell rather than capturing stale data"\n              worst=$reseed_status\n              capture_summary false || true\n              continue\n            fi\n',
            "",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live capture reseed-failure handling")
        capture = step_body(mutated, "Capture E2E screens and report")
        self.assertNotIn("reseed_status=$?", capture)

    def test_capture_step_declares_git_as_a_safe_directory(self):
        # Live-confirmed on kerzenziehen's ci-test/WFT-CI-30 run: even with
        # the full checkout mounted, git refuses to operate on it with
        # "fatal: detected dubious ownership in repository at '/workspace'"
        # -- git >=2.35's protection against a repo whose files are owned by
        # a different UID than the process running git, which is exactly
        # what a bind mount from the runner's host UID into the Playwright
        # image's own container user produces. The GIT_CONFIG_* env vars are
        # a stateless equivalent of `git config --global --add safe.directory`
        # -- no config file written into the ephemeral container.
        capture = step_body(E2E_JOB, "Capture E2E screens and report")
        self.assertIn("-e GIT_CONFIG_COUNT=1", capture)
        self.assertIn("-e GIT_CONFIG_KEY_0=safe.directory", capture)
        self.assertIn("-e GIT_CONFIG_VALUE_0=/workspace", capture)

    def test_assertion_fails_if_the_safe_directory_override_is_dropped(self):
        mutated = E2E_JOB.replace(
            "              -e GIT_CONFIG_COUNT=1 \\\n              -e GIT_CONFIG_KEY_0=safe.directory \\\n              -e GIT_CONFIG_VALUE_0=/workspace \\\n",
            "",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live capture env vars")
        capture = step_body(mutated, "Capture E2E screens and report")
        self.assertNotIn("GIT_CONFIG_COUNT", capture)

    def test_playwright_containers_run_as_the_host_uid_not_root(self):
        # Live-confirmed on kerzenziehen's ci-test/WFT-CI-30 run: the
        # containers write into the bind-mounted host checkout (node_modules,
        # pnpm's virtual store) as whatever user the image defaults to
        # (root). Root-owned files in a self-hosted runner's shared checkout
        # directory can't be removed by that runner's own (non-root) cleanup
        # process -- the NEXT run's `actions/checkout` failed outright
        # ("EACCES: permission denied, rmdir ... .pnpm-store"), and only
        # recovered because the checkout action itself falls back to
        # recreating the whole workdir. Matching the container's user to the
        # host's own UID/GID is the fix, not a per-file cleanup step.
        for name in ("Install Playwright dependencies", "Playwright specs", "Playwright quarantine specs", "Capture E2E screens and report"):
            step = step_body(E2E_JOB, name)
            self.assertIn('--user "$CI_CONTAINER_USER" \\', step, f"{name} must run as the chosen container user (host UID, or container root on a rootless slot), not whatever the image defaults to")
            self.assertIn("-e HOME=/tmp \\", step, f"{name} needs HOME set -- an arbitrary UID has no /etc/passwd entry, breaking pnpm/npm's config resolution")
        self.assertNotIn('--user "$(id -u):$(id -g)"', E2E_JOB, "the host uid is chosen once, in the user step")

    def test_the_container_user_is_the_host_uid_except_on_a_rootless_docker_slot(self):
        # In a rootless slot the slot user is uid 0 inside the daemon's user namespace: the host uid maps to a
        # sub-uid and cannot write the bind-mounted checkout (EACCES in "Install Playwright dependencies").
        step = step_body(E2E_JOB, "Choose the user of containers that write the bind-mounted checkout")
        self.assertIn('container_user="$(id -u):$(id -g)"', step)
        self.assertIn("security_options=\"$(docker info --format '{{.SecurityOptions}}')\"", step)
        # Fail closed: an empty or failing `docker info` must stop the step, never silently pick a user.
        self.assertIn('[ -z "$security_options" ]', step)
        self.assertIn("::error::docker info returned no security options", step)
        self.assertIn("exit 1", step)
        self.assertIn("set -euo pipefail", step)
        self.assertIn('*name=rootless*) container_user="0:0" ;;', step)
        self.assertIn('echo "CI_CONTAINER_USER=$container_user" >> "$GITHUB_ENV"', step)
        self.assertLess(E2E_JOB.index("- name: Choose the user of containers"), E2E_JOB.index("- name: Install Playwright dependencies"))

    def test_assertion_fails_if_a_step_drops_the_user_override(self):
        mutated = E2E_JOB.replace('--user "$CI_CONTAINER_USER" \\\n            -e HOME=/tmp \\\n', "", 1)
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live user/home lines")
        step = step_body(mutated, "Install Playwright dependencies")
        self.assertNotIn('--user "$CI_CONTAINER_USER"', step)

    def test_playwright_containers_mount_the_full_checkout_not_just_frontend(self):
        # Live-confirmed on kerzenziehen's ci-test/WFT-CI-30 run: the capture
        # script's own build-provenance check (KZ-E2E-8) shells `git rev-parse
        # HEAD`, which needs a reachable .git -- mounting only frontend-path
        # (the pre-fix version of this workflow) put .git outside the mount
        # entirely and every git-plumbing call inside the container failed.
        for name in ("Install Playwright dependencies", "Playwright specs", "Playwright quarantine specs", "Capture E2E screens and report"):
            step = step_body(E2E_JOB, name)
            self.assertIn('-v "${{ github.workspace }}:/workspace" \\', step, f"{name} must mount the full checkout, not just frontend-path")
            self.assertIn('-w "/workspace/${{ inputs.frontend-path }}" \\', step, f"{name} must still run from the frontend-path subdirectory")
            self.assertNotIn(":/workspace/frontend", step, f"{name} must not use the old frontend-only mount target")

    def test_assertion_fails_if_a_step_reverts_to_frontend_only_mount(self):
        mutated = E2E_JOB.replace(
            '-v "${{ github.workspace }}:/workspace" \\\n            -v "${{ github.workspace }}/.git:/workspace/.git:ro" \\\n',
            '-v "${{ github.workspace }}/${{ inputs.frontend-path }}:/workspace/frontend" \\\n',
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live mount lines")
        step = step_body(mutated, "Install Playwright dependencies")
        self.assertNotIn('-v "${{ github.workspace }}:/workspace" \\', step)

    def test_playwright_dependencies_are_installed_before_specs_run(self):
        # Live-confirmed on kerzenziehen's ci-test/WFT-CI-30 run:
        # `corepack enable` tries to write a SYSTEM-WIDE symlink
        # (/usr/bin/pnpx), which needs root -- directly conflicting with
        # --user "$CI_CONTAINER_USER" above. `npx` needs no shim install at
        # all (it caches in $HOME, which is writable), so it is the only
        # invocation compatible with running as a non-root, host-matching UID.
        step = step_body(E2E_JOB, "Install Playwright dependencies")
        self.assertNotIn("corepack enable", step, "corepack enable needs root for its system-wide shim; incompatible with --user")
        self.assertIn("npx --yes pnpm@${{ inputs.pnpm-version }} install --frozen-lockfile", step)
        # the step must exist strictly before "Playwright specs" in the job body
        self.assertLess(E2E_JOB.index("- name: Install Playwright dependencies"), E2E_JOB.index("- name: Playwright specs"))

    def test_assertion_fails_if_pnpm_install_is_dropped(self):
        mutated = E2E_JOB.replace("npx --yes pnpm@${{ inputs.pnpm-version }} install --frozen-lockfile", "true", 1)
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live install command")
        step = step_body(mutated, "Install Playwright dependencies")
        self.assertNotIn("pnpm install --frozen-lockfile", step)

    def test_assertion_fails_if_corepack_enable_is_reintroduced(self):
        mutated = E2E_JOB.replace(
            "npx --yes pnpm@${{ inputs.pnpm-version }} install --frozen-lockfile",
            "corepack enable && corepack prepare pnpm@${{ inputs.pnpm-version }} --activate && pnpm install --frozen-lockfile",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live install command")
        step = step_body(mutated, "Install Playwright dependencies")
        self.assertIn("corepack enable", step)

    def test_health_wait_loop_retries_and_fails_loudly(self):
        step = step_body(E2E_JOB, "Wait for app health")
        self.assertIn("curl -s -o /dev/null -w '%{http_code}'", step)
        self.assertIn('"http://127.0.0.1:$APP_PORT/api/healthz"', step)
        self.assertIn("for attempt in $(seq 1 60)", step)
        self.assertIn('echo "::error::app health check did not become ready"', step)
        self.assertIn("exit 1", step)

    def test_health_wait_accepts_any_response_but_not_connection_refused(self):
        # Live-confirmed on kerzenziehen's ci-test/WFT-CI-30 re-run: healthz's
        # shared "config" check reports 503 whenever AUTH_METHODS.social_login
        # is on with a provider missing its OAuth client_id -- true for every
        # caller's CI env by design (never provisioning real third-party
        # secrets here). Requiring status 200 would make readiness depend on
        # config this job must never supply. DB/Redis are independently
        # already proven reachable by this point (migrate just ran real SQL;
        # Redis's own docker health-cmd had to pass earlier) -- "curl got ANY
        # HTTP response" is what this step actually needs, not "got a 200".
        step = step_body(E2E_JOB, "Wait for app health")
        self.assertNotIn("curl -f", step, "must not fail out on a non-2xx status (e.g. healthz's own unrelated config-check 503)")
        self.assertIn('if [ -n "$code" ] && [ "$code" != "000" ]; then', step)

    def test_assertion_fails_if_health_check_reverts_to_requiring_200(self):
        mutated = E2E_JOB.replace(
            "            code=\"$(curl -s -o /dev/null -w '%{http_code}' \"http://127.0.0.1:$APP_PORT/api/healthz\" || true)\"\n            # curl prints the literal string \"000\" (not empty) when it never\n            # got a response at all (connection refused/reset) -- that is\n            # the \"not up yet\" case; anything else is a real HTTP response.\n            if [ -n \"$code\" ] && [ \"$code\" != \"000\" ]; then\n              exit 0\n            fi\n",
            "            if curl -fsS \"http://127.0.0.1:$APP_PORT/api/healthz\" >/dev/null; then\n              exit 0\n            fi\n",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live health-wait body")
        step = step_body(mutated, "Wait for app health")
        self.assertIn("curl -f", step)

    def test_assertion_fails_if_health_failure_path_is_removed(self):
        mutated = E2E_JOB.replace(
            '          echo "::error::app health check did not become ready"\n          docker logs "$E2E_APP_CONTAINER" || true\n          exit 1\n',
            "",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live failure path")
        step = step_body(mutated, "Wait for app health")
        self.assertNotIn('echo "::error::app health check did not become ready"', step)

    def test_health_wait_runs_after_migrate_not_before(self):
        # django_core_micha's shared /api/healthz view fails its own
        # "migrations" check (503) while any migration is pending -- waiting
        # on it BEFORE migrate is a deadlock the app can never recover from.
        # Confirmed live on kerzenziehen's ci-test/WFT-CI-30 run: Daphne was
        # up and answering the whole time, just always 503, because migrate
        # never got a chance to run first. docker exec (the migrate step)
        # needs no HTTP readiness at all, only the container running.
        migrate_idx = E2E_JOB.index("- name: Migrate and seed E2E database")
        health_idx = E2E_JOB.index("- name: Wait for app health")
        self.assertLess(migrate_idx, health_idx, "the health-wait step must come AFTER migrate, or it can never pass")

    def test_assertion_fails_if_health_wait_is_moved_back_before_migrate(self):
        mutated_job = (
            E2E_JOB.replace("      - name: Migrate and seed E2E database\n", "__MIGRATE_MARKER__\n", 1)
            .replace("      - name: Wait for app health\n", "      - name: Migrate and seed E2E database\n", 1)
            .replace("__MIGRATE_MARKER__\n", "      - name: Wait for app health\n", 1)
        )
        self.assertNotEqual(mutated_job, E2E_JOB, "fixture setup did not swap the two step headers")
        migrate_idx = mutated_job.index("- name: Migrate and seed E2E database")
        health_idx = mutated_job.index("- name: Wait for app health")
        self.assertGreater(migrate_idx, health_idx, "swap fixture did not actually invert the order")

    def test_app_port_is_loopback_only_and_parsed_from_a_single_line(self):
        step = step_body(E2E_JOB, "Start app")
        self.assertIn("-p 127.0.0.1::8000", step)
        self.assertNotRegex(step, r"docker run -d --name \"\$E2E_APP_CONTAINER\" --network \"\$E2E_NETWORK\" -p 8000 ")
        # `docker port` can emit an IPv4 AND an IPv6 line for one publish;
        # piping through `head -n1` before the port-only sed is what keeps a
        # dual-stack response from producing a multi-line APP_PORT value that
        # corrupts the GITHUB_ENV append (WFT-CI-30 blocker, regression lens).
        self.assertIn('docker port "$E2E_APP_CONTAINER" 8000/tcp | head -n1 | sed', step)

    def test_assertion_fails_if_loopback_bind_is_reverted_to_all_interfaces(self):
        mutated = E2E_JOB.replace(
            'docker run -d --name "$E2E_APP_CONTAINER" --network "$E2E_NETWORK" -p 127.0.0.1::8000 \\',
            'docker run -d --name "$E2E_APP_CONTAINER" --network "$E2E_NETWORK" -p 8000 \\',
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live bind flag")
        step = step_body(mutated, "Start app")
        self.assertNotIn("-p 127.0.0.1::8000", step)

    def test_assertion_fails_if_head_n1_is_dropped_from_port_parsing(self):
        mutated = E2E_JOB.replace(
            'docker port "$E2E_APP_CONTAINER" 8000/tcp | head -n1 | sed',
            'docker port "$E2E_APP_CONTAINER" 8000/tcp | sed',
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live port-parsing line")
        step = step_body(mutated, "Start app")
        self.assertNotIn('docker port "$E2E_APP_CONTAINER" 8000/tcp | head -n1 | sed', step)

    def test_assertion_fails_if_redis_gets_a_host_port_mapping(self):
        mutated = E2E_JOB.replace(
            "-e REDIS_HOST=\"$E2E_REDIS_CONTAINER\"",
            "-p 6379:6379 -e REDIS_HOST=localhost",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match Redis wiring")
        app = step_body(mutated, "Start app")
        self.assertIn("6379:6379", app)

    def test_specs_bucket_by_source_not_by_playwright_cli_output(self):
        # Operator decision (amended after the live proof showed the Playwright
        # image has no Docker at all): the runner resets the DB itself before
        # each spec file, so specs run ONE FILE AT A TIME rather than in one
        # bulk `playwright test` invocation. Bucketing must come from grepping
        # each file's OWN source for "@quarantine" -- never from parsing
        # Playwright's own --list/JSON-reporter output (version-fragile, never
        # actually observed in --list mode).
        specs = step_body(E2E_JOB, "Playwright specs")
        self.assertNotIn("--grep-invert", specs, "must not depend on Playwright's own --grep filtering")
        # Recursive discovery (review finding: a flat `tests/*.spec.js` glob
        # silently skips a nested file, e.g. tests/auth/login.spec.js, even
        # though Playwright's own testDir walks subdirectories by default).
        self.assertIn("find tests -name '*.spec.js'", specs)
        # Tightened to the same line as a `test(` call (review finding: a bare
        # `grep -q '@quarantine'` over the whole file also matches the string
        # appearing in a comment or unrelated literal, mis-bucketing the file).
        self.assertIn("if ! grep -qE 'test\\(.*@quarantine' \"$f\"", specs)
        self.assertNotIn("continue-on-error: true", specs)
        self.assertIn('echo "::error::no non-quarantined spec files found under tests/**/*.spec.js"', specs)
        self.assertIn("exit 1", specs)

        quarantine = step_body(E2E_JOB, "Playwright quarantine specs")
        self.assertNotIn("--grep ", quarantine, "must not depend on Playwright's own --grep filtering")
        self.assertIn("find tests -name '*.spec.js'", quarantine)
        self.assertIn("if grep -qE 'test\\(.*@quarantine' \"$f\"", quarantine)
        self.assertIn("GITHUB_STEP_SUMMARY", quarantine)
        # Both must carry if: always() -- otherwise a FAILING (gating) specs
        # step causes GitHub Actions to skip every later step by default, and
        # quarantine reporting / capture ("runs after the specs", per the
        # Envelope) would silently never happen on the one run where the
        # gate actually fires (envelope lens finding).
        self.assertIn("        if: always()\n        continue-on-error: true", quarantine)

        capture = step_body(E2E_JOB, "Capture E2E screens and report")
        self.assertIn("inputs.e2e-capture-command", capture)
        self.assertIn("        if: always()\n        continue-on-error: ${{ !inputs.e2e-capture-gate }}", capture)
        upload = step_body(E2E_JOB, "Upload E2E capture artifact")
        self.assertIn("inputs.e2e-upload-artifacts", upload)
        self.assertIn("inputs.e2e-capture-output-path", upload)

    def test_specs_and_quarantine_reseed_before_each_file_with_runner_env_set(self):
        # The job's shell reseeds via docker exec before each Playwright
        # invocation (never inside the test container), and every Playwright
        # invocation carries E2E_RESEED=runner so the app's own reseed.js /
        # capture script skip their now-impossible docker-exec reseed.
        for name in ("Playwright specs", "Playwright quarantine specs"):
            step = step_body(E2E_JOB, name)
            self.assertIn('docker exec "$E2E_APP_CONTAINER" python manage.py "${{ inputs.e2e-seed-command }}"', step)
            self.assertIn("-e E2E_RESEED=runner", step)
            self.assertIn("npx playwright test '$f'", step)

    def test_quarantine_skips_a_file_when_its_reseed_fails_rather_than_running_stale(self):
        # Same review finding as the capture loop: under `set +e`, a failed
        # reseed must not be silently ignored while the file still runs
        # against stale data.
        quarantine = step_body(E2E_JOB, "Playwright quarantine specs")
        self.assertIn("reseed_status=$?", quarantine)
        self.assertIn('if [ "$reseed_status" -ne 0 ]; then', quarantine)
        self.assertIn("continue", quarantine)

    def test_assertion_fails_if_quarantine_stops_skipping_on_reseed_failure(self):
        mutated = E2E_JOB.replace(
            'reseed_status=$?\n            if [ "$reseed_status" -ne 0 ]; then\n              echo "::warning::reseed failed before $f (quarantine) -- skipping this file rather than running it against stale data"\n              worst=$reseed_status\n              continue\n            fi\n',
            "",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live quarantine reseed-failure handling")
        quarantine = step_body(mutated, "Playwright quarantine specs")
        self.assertNotIn("reseed_status=$?", quarantine)

    def test_assertion_fails_if_gating_specs_stop_failing_loudly_on_empty_bucket(self):
        mutated = E2E_JOB.replace(
            'if [ "${#GATING_FILES[@]}" -eq 0 ]; then\n            echo "::error::no non-quarantined spec files found under tests/**/*.spec.js"\n            exit 1\n          fi\n',
            "",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live empty-bucket guard")
        specs = step_body(mutated, "Playwright specs")
        self.assertNotIn('echo "::error::no non-quarantined spec files found under tests/**/*.spec.js"', specs)

    def test_assertion_fails_if_empty_quarantine_bucket_stops_exiting_cleanly(self):
        # Review finding: the gating step's empty-bucket mutation test only
        # pinned that its OWN loud-failure text disappears -- nothing pinned
        # that an empty QUARANTINE bucket keeps exiting 0 rather than, say,
        # starting to fail the step. Mutate the quarantine empty-check away
        # and confirm the guard's own success path (exit 0, notice text) is
        # what disappears.
        mutated = E2E_JOB.replace(
            'if [ -z "$QUARANTINE_FILES" ]; then\n            echo "::notice::Playwright quarantine specs: no file tagged @quarantine yet."\n            echo \'### Playwright quarantine specs: no tests matched (nothing tagged yet)\' >> "$GITHUB_STEP_SUMMARY"\n            exit 0\n          fi\n',
            "",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live quarantine empty-bucket guard")
        quarantine = step_body(mutated, "Playwright quarantine specs")
        self.assertNotIn("no file tagged @quarantine yet", quarantine)

    def test_assertion_fails_if_reseed_is_dropped_from_the_specs_loop(self):
        mutated = E2E_JOB.replace(
            'echo "::notice::reseeding before $f"\n            docker exec "$E2E_APP_CONTAINER" python manage.py "${{ inputs.e2e-seed-command }}"\n',
            "",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live reseed line in the specs loop")
        specs = step_body(mutated, "Playwright specs")
        self.assertNotIn('docker exec "$E2E_APP_CONTAINER" python manage.py "${{ inputs.e2e-seed-command }}"', specs)

    def test_assertion_fails_if_quarantine_loses_its_always_gate(self):
        mutated = E2E_JOB.replace(
            "      - name: Playwright quarantine specs\n        id: quarantine\n        if: always()\n        continue-on-error: true",
            "      - name: Playwright quarantine specs\n        id: quarantine\n        continue-on-error: true",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live quarantine step header")
        quarantine = step_body(mutated, "Playwright quarantine specs")
        self.assertNotIn("        if: always()\n        continue-on-error: true", quarantine)

    def test_assertion_fails_if_capture_loses_its_always_gate(self):
        mutated = E2E_JOB.replace(
            "      - name: Capture E2E screens and report\n        if: always()\n        continue-on-error: ${{ !inputs.e2e-capture-gate }}",
            "      - name: Capture E2E screens and report\n        continue-on-error: ${{ !inputs.e2e-capture-gate }}",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match live capture step header")
        capture = step_body(mutated, "Capture E2E screens and report")
        self.assertNotIn("        if: always()\n        continue-on-error: ${{ !inputs.e2e-capture-gate }}", capture)

    def test_assertion_fails_if_quarantine_becomes_blocking(self):
        mutated = E2E_JOB.replace(
            "        continue-on-error: true\n        working-directory: ${{ inputs.frontend-path }}\n        run: |\n          set +e\n          QUARANTINE_FILES",
            "        working-directory: ${{ inputs.frontend-path }}\n        run: |\n          set -euo pipefail\n          QUARANTINE_FILES",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match quarantine step")
        quarantine = step_body(mutated, "Playwright quarantine specs")
        self.assertNotIn("continue-on-error: true", quarantine)

    def test_cleanup_is_unconditional_and_removes_all_resources(self):
        cleanup = step_body(E2E_JOB, "Cleanup E2E containers, network, and image")
        self.assertIn("if: always()", cleanup)
        for variable in ("E2E_APP_CONTAINER", "E2E_REDIS_CONTAINER", "E2E_DB_CONTAINER"):
            self.assertIn(variable, cleanup)
        self.assertIn("docker network rm \"$E2E_NETWORK\"", cleanup)
        self.assertIn("docker image rm -f \"$CI_IMAGE\"", cleanup)

    def test_assertion_fails_if_cleanup_is_not_always(self):
        mutated = E2E_JOB.replace(
            "      - name: Cleanup E2E containers, network, and image\n        if: always()",
            "      - name: Cleanup E2E containers, network, and image\n        if: success()",
            1,
        )
        self.assertNotEqual(mutated, E2E_JOB, "fixture setup did not match cleanup step")
        cleanup = step_body(mutated, "Cleanup E2E containers, network, and image")
        self.assertNotIn("if: always()", cleanup)


def load_e2e_steps(workflow_text=CI_WORKFLOW):
    """Parsed with a real YAML loader (WFT-CI-32) -- WFT-CI-31 showed that
    string-slicing checks miss invalid YAML entirely; this also guarantees
    each step is read structurally (by its `name` key), never by a text
    boundary that could drift."""
    import yaml

    data = yaml.safe_load(workflow_text)
    return data["jobs"]["e2e"]["steps"]


def find_step(steps, name):
    for step in steps:
        if step.get("name") == name:
            return step
    raise AssertionError(f"step not found: {name}")


class WftCi32StructuralTests(unittest.TestCase):
    """WFT-CI-32: traces + error context survive a failing e2e spec."""

    def test_gating_and_quarantine_specs_run_with_trace_retain_on_failure(self):
        steps = load_e2e_steps()
        gating = find_step(steps, "Playwright specs")
        quarantine = find_step(steps, "Playwright quarantine specs")
        self.assertIn("--trace retain-on-failure", gating["run"])
        self.assertIn("--trace retain-on-failure", quarantine["run"])

    def test_assertion_fails_if_gating_trace_flag_is_dropped(self):
        mutated_text = CI_WORKFLOW.replace(
            "npx playwright test '$f' --trace retain-on-failure$OUTPUT_ARGS\"; then",
            "npx playwright test '$f'$OUTPUT_ARGS\"; then",
            1,
        )
        self.assertNotEqual(mutated_text, CI_WORKFLOW, "fixture setup did not match live gating invocation")
        gating = find_step(load_e2e_steps(mutated_text), "Playwright specs")
        self.assertNotIn("--trace retain-on-failure", gating["run"])

    def test_quarantine_isolates_each_invocations_output_directory(self):
        # Review-anticipated gap: the gating loop stops at the first failure
        # (only one invocation's output ever exists), but the quarantine loop
        # keeps iterating after a failure, and Playwright wipes test-results/
        # at the START of every invocation -- a second file's run would
        # otherwise silently erase the first file's trace.
        quarantine = find_step(load_e2e_steps(), "Playwright quarantine specs")["run"]
        self.assertIn(
            'OUTPUT_SUBDIR="test-results/$(printf \'%03d\' "$idx")-$(echo "$f" | tr \'/\' \'-\')"',
            quarantine,
        )
        self.assertIn("--output '$OUTPUT_SUBDIR'", quarantine)

    def test_quarantine_output_subdir_is_disambiguated_by_loop_position(self):
        # Review finding (independently raised by my own pass, the regression
        # lens, and the envelope lens): tr '/' '-' alone can collide two
        # distinct spec paths into the same subdirectory name (e.g.
        # "a/b.spec.js" and a literal "a-b.spec.js" both sanitize to
        # "a-b.spec.js"), silently overwriting one trace with another's. The
        # idx prefix (the loop position, zero-padded) makes that impossible.
        quarantine = find_step(load_e2e_steps(), "Playwright quarantine specs")["run"]
        self.assertIn("idx=0", quarantine)
        self.assertIn("idx=$((idx + 1))", quarantine)

    def test_assertion_fails_if_quarantine_output_subdir_loses_its_index_prefix(self):
        mutated_text = CI_WORKFLOW.replace(
            'OUTPUT_SUBDIR="test-results/$(printf \'%03d\' "$idx")-$(echo "$f" | tr \'/\' \'-\')"',
            'OUTPUT_SUBDIR="test-results/$(echo "$f" | tr \'/\' \'-\')"',
            1,
        )
        self.assertNotEqual(mutated_text, CI_WORKFLOW, "fixture setup did not match live OUTPUT_SUBDIR computation")
        quarantine = find_step(load_e2e_steps(mutated_text), "Playwright quarantine specs")["run"]
        self.assertNotIn("printf '%03d' \"$idx\"", quarantine)

    def test_assertion_fails_if_quarantine_output_isolation_is_dropped(self):
        mutated_text = CI_WORKFLOW.replace(
            "npx playwright test '$f' --trace retain-on-failure --output '$OUTPUT_SUBDIR'\"",
            "npx playwright test '$f' --trace retain-on-failure\"",
            1,
        )
        self.assertNotEqual(mutated_text, CI_WORKFLOW, "fixture setup did not match live quarantine invocation")
        quarantine = find_step(load_e2e_steps(mutated_text), "Playwright quarantine specs")
        self.assertNotIn("--output", quarantine["run"])

    def test_quarantine_reports_its_own_failure_as_a_step_output(self):
        # `failure()` alone cannot see a quarantine-only failure: this step's
        # own `continue-on-error: true` reports its conclusion as success
        # regardless of its internal exit code, so the upload step's `if:`
        # needs this step's OWN output instead.
        quarantine = find_step(load_e2e_steps(), "Playwright quarantine specs")
        self.assertIn('echo "had_failure=$([ "$worst" -ne 0 ] && echo true || echo false)" >> "$GITHUB_OUTPUT"', quarantine["run"])

    def test_assertion_fails_if_quarantine_stops_reporting_had_failure(self):
        mutated_text = CI_WORKFLOW.replace(
            '          echo "had_failure=$([ "$worst" -ne 0 ] && echo true || echo false)" >> "$GITHUB_OUTPUT"\n',
            "",
            1,
        )
        self.assertNotEqual(mutated_text, CI_WORKFLOW, "fixture setup did not match live had_failure output line")
        quarantine = find_step(load_e2e_steps(mutated_text), "Playwright quarantine specs")
        self.assertNotIn("had_failure", quarantine["run"])

    def test_upload_failure_artifact_step_is_correctly_wired(self):
        upload = find_step(load_e2e_steps(), "Upload E2E failure artifacts")
        self.assertEqual(
            upload["if"],
            "${{ always() && inputs.e2e-upload-artifacts && (failure() || steps.quarantine.outputs.had_failure == 'true') }}",
        )
        self.assertEqual(upload["with"]["name"], "e2e-failures-${{ github.run_id }}-${{ github.run_attempt }}")
        self.assertEqual(upload["with"]["path"], "${{ inputs.frontend-path }}/test-results")
        self.assertEqual(upload["with"]["retention-days"], 7)
        # `warn`, not `ignore`: a clean run never reaches this step (the `if:`
        # is false), so this only fires on an actual failure -- and a failure
        # with nothing to upload (sec-review finding: e.g. the container
        # crashed before Playwright could write anything) should say so, not
        # stay silent. Matches the existing capture-artifact step's own value.
        self.assertEqual(upload["with"]["if-no-files-found"], "warn")

    def test_had_failure_is_unset_on_the_early_exit_no_quarantine_files_path(self):
        # Tests-lens finding: the echo of `had_failure` must sit AFTER the
        # early-exit guard's own `exit 0` (no @quarantine-tagged files found
        # yet) -- otherwise that branch would never reach it, and the upload
        # step's `if:` would read an unset output. GitHub Actions treats an
        # unset step output as the empty string, so `== 'true'` is correctly
        # false there -- but only by virtue of this ordering, pinned here.
        quarantine_run = find_step(load_e2e_steps(), "Playwright quarantine specs")["run"]
        early_exit_marker = "no file tagged @quarantine yet"
        early_exit_pos = quarantine_run.index(early_exit_marker)
        early_exit_block_end = quarantine_run.index("exit 0", early_exit_pos)
        text_before_early_exit = quarantine_run[:early_exit_block_end]
        self.assertNotIn("had_failure", text_before_early_exit)

    def test_assertion_fails_if_had_failure_echo_moves_before_the_early_exit(self):
        marker = '            echo "::notice::Playwright quarantine specs: no file tagged @quarantine yet."\n'
        hoisted = (
            '            echo "had_failure=$([ "$worst" -ne 0 ] && echo true || echo false)" '
            '>> "$GITHUB_OUTPUT"\n' + marker
        )
        mutated_text = CI_WORKFLOW.replace(marker, hoisted, 1)
        self.assertNotEqual(mutated_text, CI_WORKFLOW, "fixture setup did not match live early-exit notice line")
        quarantine_run = find_step(load_e2e_steps(mutated_text), "Playwright quarantine specs")["run"]
        early_exit_marker = "no file tagged @quarantine yet"
        early_exit_pos = quarantine_run.index(early_exit_marker)
        early_exit_block_end = quarantine_run.index("exit 0", early_exit_pos)
        text_before_early_exit = quarantine_run[:early_exit_block_end]
        self.assertIn("had_failure", text_before_early_exit)

    def test_app_log_is_saved_into_the_same_artifact_on_a_failure(self):
        # Envelope amendment 2026-10-02: every diagnosis so far needed the
        # trace and the backend log of the same time window side by side.
        # E2E_APP_CONTAINER is a fresh per-run container (named with
        # run_id/run_attempt), so a plain `docker logs` with no --since
        # flag already covers exactly "since the job started" -- mirrors
        # the health-check-timeout path's own call to the same command.
        step = find_step(load_e2e_steps(), "Save app container log for failed specs")
        self.assertEqual(
            step["if"],
            "${{ always() && inputs.e2e-upload-artifacts && (failure() || steps.quarantine.outputs.had_failure == 'true') }}",
        )
        self.assertIn('docker logs "$E2E_APP_CONTAINER" > test-results/docker-logs-app.log', step["run"])

    def test_assertion_fails_if_app_log_capture_is_dropped(self):
        mutated_text = CI_WORKFLOW.replace(
            '          docker logs "$E2E_APP_CONTAINER" > test-results/docker-logs-app.log 2>&1 || true\n',
            "",
            1,
        )
        self.assertNotEqual(mutated_text, CI_WORKFLOW, "fixture setup did not match live app-log capture line")
        step = find_step(load_e2e_steps(mutated_text), "Save app container log for failed specs")
        self.assertNotIn("docker logs", step["run"])

    def test_app_log_step_fires_on_the_exact_same_condition_as_the_upload_step(self):
        # Tests-lens finding: each step's `if:` was only ever checked against
        # a hardcoded literal, so the two could silently drift apart (e.g. the
        # upload step narrowing to `failure()` alone) without either
        # assertion catching it. Compare the two LIVE values directly.
        steps = load_e2e_steps()
        log_step = find_step(steps, "Save app container log for failed specs")
        upload_step = find_step(steps, "Upload E2E failure artifacts")
        self.assertEqual(log_step["if"], upload_step["if"])

    def test_assertion_fails_if_the_two_conditions_diverge(self):
        mutated_text = CI_WORKFLOW.replace(
            "        if: ${{ always() && inputs.e2e-upload-artifacts && (failure() || steps.quarantine.outputs.had_failure == 'true') }}\n"
            "        uses: actions/upload-artifact@65c4c4a1ddee5b72f698fdd19549f0f0fb45cf08  # v4.6.0",
            "        if: ${{ failure() }}\n"
            "        uses: actions/upload-artifact@65c4c4a1ddee5b72f698fdd19549f0f0fb45cf08  # v4.6.0",
            1,
        )
        self.assertNotEqual(mutated_text, CI_WORKFLOW, "fixture setup did not match live upload step if/uses pair")
        steps = load_e2e_steps(mutated_text)
        log_step = find_step(steps, "Save app container log for failed specs")
        upload_step = find_step(steps, "Upload E2E failure artifacts")
        self.assertNotEqual(log_step["if"], upload_step["if"])

    def test_app_log_step_runs_before_cleanup_removes_the_container(self):
        steps = load_e2e_steps()
        names = [s.get("name") for s in steps]
        self.assertLess(
            names.index("Playwright quarantine specs"),
            names.index("Save app container log for failed specs"),
        )
        self.assertLess(
            names.index("Save app container log for failed specs"),
            names.index("Upload E2E failure artifacts"),
        )
        self.assertLess(
            names.index("Upload E2E failure artifacts"),
            names.index("Cleanup E2E containers, network, and image"),
        )

    def test_assertion_fails_if_upload_step_loses_its_conditional(self):
        mutated_text = CI_WORKFLOW.replace(
            "        if: ${{ always() && inputs.e2e-upload-artifacts && (failure() || steps.quarantine.outputs.had_failure == 'true') }}\n        uses: actions/upload-artifact@65c4c4a1ddee5b72f698fdd19549f0f0fb45cf08  # v4.6.0\n        with:\n          name: e2e-failures-${{ github.run_id }}-${{ github.run_attempt }}",
            "        uses: actions/upload-artifact@65c4c4a1ddee5b72f698fdd19549f0f0fb45cf08  # v4.6.0\n        with:\n          name: e2e-failures-${{ github.run_id }}-${{ github.run_attempt }}",
            1,
        )
        self.assertNotEqual(mutated_text, CI_WORKFLOW, "fixture setup did not match live upload step header")
        upload = find_step(load_e2e_steps(mutated_text), "Upload E2E failure artifacts")
        self.assertNotIn("if", upload)

    def test_upload_step_is_positioned_after_quarantine_before_capture(self):
        steps = load_e2e_steps()
        names = [s.get("name") for s in steps]
        self.assertLess(
            names.index("Playwright quarantine specs"),
            names.index("Upload E2E failure artifacts"),
        )
        self.assertLess(
            names.index("Stop E2E stack"),
            names.index("Upload E2E failure artifacts"),
        )

    def test_job_summary_names_the_artifact_next_to_the_failed_spec(self):
        steps = load_e2e_steps()
        gating = find_step(steps, "Playwright specs")["run"]
        quarantine = find_step(steps, "Playwright quarantine specs")["run"]
        self.assertNotIn("Trace + error context: artifact", gating)
        self.assertNotIn("Trace + error context: artifact", quarantine)


class WftCi35MailDirectoryTests(unittest.TestCase):
    def test_mail_directory_input_is_opt_in_boolean(self):
        self.assertRegex(INPUTS_BLOCK, r"      e2e-mail-dir:\n        type: boolean\n        default: false(?:\n|\Z)")

    def test_setup_is_gated_and_owns_mount_construction(self):
        setup = step_body(E2E_JOB, "Prepare shared E2E mail directory")
        self.assertEqual(setup.splitlines()[0], "        if: ${{ inputs.e2e-mail-dir }}")
        self.assertIn('rm -rf "$mail_dir"', setup)
        self.assertIn('mail_dir="$RUNNER_TEMP/e2e-mail"', setup)
        self.assertIn('echo "E2E_MAIL_HOST_DIR=$mail_dir"', setup)
        self.assertIn('chmod 0777 "$mail_dir"', setup)
        self.assertIn("$mail_dir:/e2e-mail", setup)
        self.assertIn("$mail_dir:/e2e-mail:ro", setup)
        outside_setup = E2E_JOB.replace(setup, "")
        self.assertNotIn(":/e2e-mail", outside_setup)
        cleanup = step_body(E2E_JOB, "Cleanup E2E containers, network, and image")
        self.assertIn('if [ -n "${E2E_MAIL_HOST_DIR:-}" ]; then rm -rf "$E2E_MAIL_HOST_DIR" || true; fi', cleanup)
        self.assertNotIn("RUNNER_TEMP", cleanup)
        self.assertIn("E2E_MAIL_APP_ARGS", outside_setup)
        self.assertIn("E2E_MAIL_PW_ARGS", outside_setup)

    def test_app_and_every_playwright_invocation_receive_mail_args(self):
        start = step_body(E2E_JOB, "Start app")
        self.assertIn("${E2E_MAIL_APP_ARGS:-}", start)
        self.assertEqual(E2E_JOB.count("${{ inputs.e2e-playwright-image }}"), 5)
        self.assertEqual(E2E_JOB.count("${E2E_MAIL_PW_ARGS:-}"), 5)

    def test_failure_artifact_copies_mail_directory(self):
        copy_step = step_body(E2E_JOB, "Copy E2E mail files for failed specs")
        self.assertIn("inputs.e2e-mail-dir", copy_step)
        self.assertIn('cp -a "$E2E_MAIL_HOST_DIR/." test-results/e2e-mail/ || true', copy_step)
        self.assertLess(E2E_JOB.index("Copy E2E mail files for failed specs"), E2E_JOB.index("Upload E2E failure artifacts"))

    def test_cleanup_removes_mail_directory_when_created(self):
        cleanup = step_body(E2E_JOB, "Cleanup E2E containers, network, and image")
        self.assertIn('if [ -n "${E2E_MAIL_HOST_DIR:-}" ]; then rm -rf "$E2E_MAIL_HOST_DIR" || true; fi', cleanup)
        self.assertNotIn("RUNNER_TEMP", cleanup)


class WftCi36FailedMailCopyTests(unittest.TestCase):
    def test_failed_spec_copy_requires_prepared_mail_directory_and_refuses_empty_value(self):
        self.assertTrue(mail_copy_step_is_guarded(E2E_JOB))
        copy_step = step_body(E2E_JOB, "Copy E2E mail files for failed specs")
        self.assertIn('cp -a "$E2E_MAIL_HOST_DIR/." test-results/e2e-mail/ || true', copy_step)

    def test_guard_predicate_rejects_missing_if_guard_or_shell_refusal(self):
        missing_if_guard = E2E_JOB.replace("env.E2E_MAIL_HOST_DIR != '' && ", "", 1)
        self.assertNotEqual(missing_if_guard, E2E_JOB, "fixture setup did not match mail-copy if guard")
        self.assertFalse(mail_copy_step_is_guarded(missing_if_guard))

        missing_refusal = E2E_JOB.replace(
            '          : "${E2E_MAIL_HOST_DIR:?E2E_MAIL_HOST_DIR was not prepared}"\n',
            "",
            1,
        )
        self.assertNotEqual(missing_refusal, E2E_JOB, "fixture setup did not match mail-copy refusal")
        self.assertFalse(mail_copy_step_is_guarded(missing_refusal))

    @unittest.skipIf(sys.platform == "win32" or shutil.which("bash") is None, "requires bash on a non-Windows host")
    def test_unset_mail_directory_fails_before_copy_or_output_creation(self):
        copy_step = step_body(E2E_JOB, "Copy E2E mail files for failed specs")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            workdir = root / "work"
            bin_dir = root / "bin"
            workdir.mkdir()
            bin_dir.mkdir()
            cp_log = root / "cp-args.log"
            # Log-only stub: it must NEVER forward to the real cp here. If the step ever
            # regressed to the old unguarded `cp -a "$E2E_MAIL_HOST_DIR/." ...`, a forwarding
            # stub would copy the whole filesystem root into the temp directory.
            cp_stub = bin_dir / "cp"
            cp_stub.write_text(
                '#!/usr/bin/env bash\nprintf \'%s\\n\' "$@" >> "$CP_LOG"\n',
                encoding="utf-8",
            )
            cp_stub.chmod(0o755)
            script = root / "copy-mail.sh"
            script.write_text(shell_body(copy_step), encoding="utf-8")

            environment = dict(os.environ)
            environment.pop("E2E_MAIL_HOST_DIR", None)
            environment.update(
                PATH=f"{bin_dir}{os.pathsep}{environment.get('PATH', '')}",
                CP_LOG=str(cp_log),
            )
            result = subprocess.run(
                [shutil.which("bash"), str(script)], cwd=workdir, env=environment,
                capture_output=True, text=True, check=False,
            )

            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            logged_args = cp_log.read_text(encoding="utf-8").splitlines() if cp_log.exists() else []
            self.assertFalse(any(argument.endswith("/.") for argument in logged_args), logged_args)
            self.assertFalse((workdir / "test-results").exists())

    @unittest.skipIf(sys.platform == "win32" or shutil.which("bash") is None, "requires bash on a non-Windows host")
    def test_prepared_mail_directory_is_copied_into_failure_artifact(self):
        copy_step = step_body(E2E_JOB, "Copy E2E mail files for failed specs")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            workdir = root / "work"
            bin_dir = root / "bin"
            source = root / "mail"
            workdir.mkdir()
            bin_dir.mkdir()
            source.mkdir()
            (source / "message.eml").write_text("failed spec mail", encoding="utf-8")
            cp_log = root / "cp-args.log"
            real_cp = shutil.which("cp")
            self.assertIsNotNone(real_cp, "cp is required for the shell behavior check")
            cp_stub = bin_dir / "cp"
            cp_stub.write_text(
                '#!/usr/bin/env bash\nprintf \'%s\\n\' "$@" >> "$CP_LOG"\nexec "$REAL_CP" "$@"\n',
                encoding="utf-8",
            )
            cp_stub.chmod(0o755)
            script = root / "copy-mail.sh"
            script.write_text(shell_body(copy_step), encoding="utf-8")

            environment = dict(os.environ)
            environment.update(
                E2E_MAIL_HOST_DIR=str(source),
                PATH=f"{bin_dir}{os.pathsep}{environment.get('PATH', '')}",
                CP_LOG=str(cp_log),
                REAL_CP=real_cp,
            )
            result = subprocess.run(
                [shutil.which("bash"), str(script)], cwd=workdir, env=environment,
                capture_output=True, text=True, check=False,
            )

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(
                (workdir / "test-results/e2e-mail/message.eml").read_text(encoding="utf-8"),
                "failed spec mail",
            )
            self.assertTrue(any(argument.endswith("/.") for argument in cp_log.read_text(encoding="utf-8").splitlines()))


class WftCi37CaptureGateTests(unittest.TestCase):
    def test_capture_gate_is_opt_in_and_rejects_run_e2e_false(self):
        self.assertRegex(INPUTS_BLOCK, r"      e2e-capture-gate:\n        description: '[^\n]+'\n        type: boolean\n        default: false\n")
        guard = step_body(VALIDATE_JOB, "e2e-capture-gate requires run-e2e")
        self.assertIn("if: ${{ inputs.e2e-capture-gate && !inputs.run-e2e }}", guard)
        self.assertIn("exit 1", guard)

    def test_capture_failure_policy_and_artifact_upload_are_gated_correctly(self):
        capture = step_body(E2E_JOB, "Capture E2E screens and report")
        upload = step_body(E2E_JOB, "Upload E2E capture artifact")
        self.assertIn("if: always()", capture)
        self.assertIn("continue-on-error: ${{ !inputs.e2e-capture-gate }}", capture)
        self.assertIn("inputs.e2e-upload-artifacts", upload)
        self.assertIn("inputs.e2e-capture-output-path", upload)
        steps = load_e2e_steps()
        names = [step.get("name") for step in steps]
        self.assertLess(names.index("Capture E2E screens and report"), names.index("Upload E2E capture artifact"))
        self.assertLess(names.index("Upload E2E capture artifact"), names.index("Cleanup E2E containers, network, and image"))
        parsed_upload = find_step(steps, "Upload E2E capture artifact")
        self.assertEqual(parsed_upload["if"], "${{ always() && inputs.e2e-upload-artifacts }}")
        self.assertTrue(parsed_upload["uses"].startswith("actions/upload-artifact@"))
        self.assertEqual(parsed_upload["with"]["name"], "e2e-capture-${{ github.run_id }}-${{ github.run_attempt }}")
        self.assertEqual(parsed_upload["with"]["path"], "${{ inputs.frontend-path }}/${{ inputs.e2e-capture-output-path }}")

    def assert_artifact_retention(self, steps):
        self.assertEqual(find_step(steps, "Upload E2E capture artifact")["with"].get("retention-days"), 14)
        self.assertEqual(find_step(steps, "Upload E2E failure artifacts")["with"].get("retention-days"), 7)

    def test_capture_artifact_expires_after_fourteen_days_and_failure_artifact_keeps_seven(self):
        self.assert_artifact_retention(load_e2e_steps())

    def test_assertion_fails_if_capture_artifact_loses_or_changes_its_retention(self):
        for replacement in ("", "          retention-days: 90\n"):
            mutated_text = CI_WORKFLOW.replace("          retention-days: 14\n", replacement, 1)
            self.assertNotEqual(mutated_text, CI_WORKFLOW, "fixture setup did not match live capture retention line")
            with self.assertRaises(AssertionError):
                self.assert_artifact_retention(load_e2e_steps(mutated_text))

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash")
    def test_extracted_capture_shell_honors_gate_for_all_failure_modes(self):
        capture_step = step_body(E2E_JOB, "Capture E2E screens and report")
        scenarios = (
            ("enabled success", True, 0, "cell-a", 0, 0, 0),
            ("enabled capture failure", True, 0, "cell-a", 0, 7, 7),
            ("disabled capture failure", False, 0, "cell-a", 0, 7, 0),
            ("enabled enumeration failure", True, 5, "cell-a", 0, 0, 5),
            ("disabled enumeration failure", False, 5, "cell-a", 0, 0, 0),
            ("enabled empty cells", True, 0, "", 0, 0, 1),
            ("disabled empty cells", False, 0, "", 0, 0, 0),
            ("enabled reseed failure", True, 0, "cell-a", 6, 0, 6),
            ("disabled reseed failure", False, 0, "cell-a", 6, 0, 0),
            ("enabled earlier capture failure", True, 0, "cell-a cell-b", 0, 7, 7),
            ("enabled earlier reseed failure", True, 0, "cell-a cell-b", 6, 0, 6),
        )
        for label, gate, enum_status, cells, reseed_status, capture_status, expected in scenarios:
            with self.subTest(scenario=label), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                bin_dir = root / "bin"
                bin_dir.mkdir()
                docker_stub = bin_dir / "docker"
                docker_stub.write_text(
                    "#!/usr/bin/env bash\n"
                    "printf '%s\\n' \"$*\" >> \"$DOCKER_LOG\"\n"
                    "joined=\" $* \"\n"
                    "if [[ \"$joined\" == *\"node -e\"* ]]; then\n"
                    "  printf '%s' \"$CELLS\"\n"
                    "  exit \"$ENUM_STATUS\"\n"
                    "fi\n"
                    "if [ \"$1\" = exec ]; then\n"
                    "  if [ \"$(grep -c '^exec app' \"$DOCKER_LOG\")\" = 1 ]; then exit \"$RESEED_STATUS\"; fi\n"
                    "  exit 0\n"
                    "fi\n"
                    "if [[ \"$joined\" == *\"capture.js\"* && \"$joined\" == *\"--routes=cell-a\"* ]]; then exit \"$CAPTURE_STATUS\"; fi\n"
                    "exit 0\n",
                    encoding="utf-8",
                )
                docker_stub.chmod(0o755)
                script = root / "capture.sh"
                script_text = shell_body(capture_step)
                script_text = script_text.replace("${{ inputs.e2e-capture-gate }}", "true" if gate else "false")
                script_text = script_text.replace("${{ inputs.e2e-playwright-image }}", "fixture-image")
                script_text = script_text.replace("${{ inputs.frontend-path }}", "frontend")
                script_text = script_text.replace("${{ github.workspace }}", str(root))
                script_text = script_text.replace("${{ inputs.e2e-seed-command }}", "seed")
                script_text = script_text.replace("${{ inputs.e2e-capture-command }}", "node tests/capture/capture.js")
                # Constrain PATH and refuse a real Docker binary before running
                # the extracted workflow, including under Windows Git Bash.
                script_text = 'PATH="$PWD/bin:/usr/bin:/bin"\nexport PATH\n[ "$(command -v docker)" = "$PWD/bin/docker" ] || exit 99\n' + script_text
                script.write_text(script_text, encoding="utf-8")
                docker_log = root / "docker.log"
                environment = dict(os.environ)
                environment.update(
                    PATH=f"{bin_dir}{os.pathsep}{environment.get('PATH', '')}",
                    DOCKER_LOG=str(docker_log),
                    CELLS=cells,
                    ENUM_STATUS=str(enum_status),
                    RESEED_STATUS=str(reseed_status),
                    CAPTURE_STATUS=str(capture_status),
                    CI_CONTAINER_USER="1000:1000",
                    E2E_APP_CONTAINER="app",
                    APP_PORT="8000",
                )
                environment.pop("BASH_ENV", None)
                result = subprocess.run(
                    [CAPTURE_BASH, "--noprofile", "--norc", str(script)], cwd=root, env=environment,
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                calls = docker_log.read_text(encoding="utf-8").splitlines()
                self.assertIn("node -e", "\n".join(calls))
                if enum_status or not cells:
                    self.assertEqual(len(calls), 1, calls)
                elif reseed_status:
                    self.assertTrue(any(call.startswith("exec app") for call in calls), calls)
                    self.assertFalse(any("--routes=cell-a" in call for call in calls), calls)
                    if len(cells.split()) > 1:
                        self.assertTrue(any("--routes=cell-b" in call for call in calls), calls)
                elif capture_status == 7:
                    self.assertTrue(any("capture.js" in call for call in calls), calls)

class WftCi38SpecFailureTests(unittest.TestCase):
    def test_collection_input_is_opt_in_and_requires_run_e2e(self):
        self.assertRegex(
            INPUTS_BLOCK,
            r"      e2e-collect-spec-failures:\n        description: '[^\n]+'\n        type: boolean\n        default: false\n",
        )
        guard = step_body(VALIDATE_JOB, "e2e-collect-spec-failures requires run-e2e")
        self.assertIn("inputs.e2e-collect-spec-failures && !inputs.run-e2e", guard)
        self.assertIn("exit 1", guard)

    def test_regular_outputs_are_isolated_and_failure_artifact_is_retained(self):
        specs = step_body(E2E_JOB, "Playwright specs")
        quarantine = step_body(E2E_JOB, "Playwright quarantine specs")
        self.assertIn('OUTPUT_SUBDIR="test-results/regular-$(printf \'%03d\' "$idx")-', specs)
        self.assertIn("OUTPUT_ARGS=\" --output '$OUTPUT_SUBDIR'\"", specs)
        self.assertIn('--trace retain-on-failure$OUTPUT_ARGS', specs)
        self.assertIn('OUTPUT_SUBDIR="test-results/$(printf \'%03d\' "$idx")-', quarantine)
        upload = find_step(load_e2e_steps(), "Upload E2E failure artifacts")
        self.assertEqual(upload["with"]["path"], "${{ inputs.frontend-path }}/test-results")
        self.assertEqual(upload["with"]["retention-days"], 7)
        self.assertIn("failure()", upload["if"])

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_false_input_exits_on_first_spec_failure(self):
        result, calls, _ = self._run_regular(collect=False, fail_spec="tests/first.spec.js")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self._spec_calls(calls), ["tests/first.spec.js"])
        self.assertEqual(self._reseed_count(calls), 1)
        self.assertFalse(any("--output" in call for call in calls))

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_collection_runs_later_specs_after_failure_and_fails_job(self):
        result, calls, markers = self._run_regular(collect=True, fail_spec="tests/first.spec.js")
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self._spec_calls(calls), ["tests/first.spec.js", "tests/second.spec.js"])
        self.assertEqual(self._reseed_count(calls), 2)
        playwright_runs = [call for call in calls if "npx playwright test" in call]
        self.assertEqual(len(playwright_runs), 2, calls)
        for call in playwright_runs:
            self.assertIn("--network container:app", call)
            self.assertIn("-e PLAYWRIGHT_BASE_URL=http://127.0.0.1:8000", call)
            self.assertNotIn("--network host", call)
            self.assertNotIn("$APP_PORT", call)
        self.assertEqual(sorted(markers.values()), ["tests/first.spec.js", "tests/second.spec.js"])

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_collection_all_pass_returns_zero(self):
        for collect in (False, True):
            with self.subTest(collect=collect):
                result, calls, _ = self._run_regular(collect=collect)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self._spec_calls(calls), ["tests/first.spec.js", "tests/second.spec.js"])

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_reseed_failure_is_fatal_before_running_stale_spec(self):
        result, calls, _ = self._run_regular(
            collect=True, fail_spec="tests/first.spec.js", reseed_fail_at=2
        )
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self._spec_calls(calls), ["tests/first.spec.js"])
        self.assertEqual(self._reseed_count(calls), 2)

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_empty_regular_spec_set_is_fatal(self):
        result, calls, _ = self._run_regular(collect=True, spec_files=())
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self._spec_calls(calls), [])
        self.assertEqual(calls, [])

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_colliding_regular_names_keep_markers_when_quarantine_runs_afterward(self):
        files = ("tests/a/b.spec.js", "tests/a-b.spec.js", "tests/quarantine.spec.js")
        result, calls, workdir = self._run_regular(
            collect=True,
            fail_spec="tests/a/b.spec.js",
            spec_files=files,
            run_quarantine=True,
        )
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        spec_calls = self._spec_calls(calls)
        expected = ["tests/a-b.spec.js", "tests/a/b.spec.js", "tests/quarantine.spec.js"]
        self.assertEqual(spec_calls, expected)
        markers = workdir
        self.assertEqual(len(markers), 3, markers)
        self.assertEqual(
            sorted(markers.values()),
            sorted(files),
        )
        self.assertEqual(
            set(markers),
            {
                "regular-001-tests-a-b.spec.js",
                "regular-002-tests-a-b.spec.js",
                "001-tests-quarantine.spec.js",
            },
        )

    @staticmethod
    def _spec_calls(calls):
        result = []
        for call in calls:
            match = re.search(r"playwright test '([^']+)'", call)
            if match:
                result.append(match.group(1))
        return result

    @staticmethod
    def _reseed_count(calls):
        return sum(call.startswith("exec app ") for call in calls)

    def _run_regular(
        self,
        *,
        collect,
        selection="",
        fail_spec="",
        reseed_fail_at=0,
        spec_files=("tests/first.spec.js", "tests/second.spec.js"),
        run_quarantine=False,
    ):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            root = Path(temporary)
            workdir = root / "frontend"
            bin_dir = root / "bin"
            workdir.mkdir()
            bin_dir.mkdir()
            for spec in spec_files:
                if not spec.endswith("quarantine.spec.js"):
                    source = workdir / spec
                    source.parent.mkdir(parents=True, exist_ok=True)
                    source.write_text("test('regular spec', () => {});\n", encoding="utf-8")
                else:
                    source = workdir / spec
                    source.parent.mkdir(parents=True, exist_ok=True)
                    source.write_text("test('@quarantine spec', () => {});\n", encoding="utf-8")

            docker_stub = bin_dir / "docker"
            docker_stub.write_text(
                "#!/usr/bin/env bash\n"
                "joined=\"$*\"\n"
                "printf '%s\\n' \"$joined\" >> \"$DOCKER_LOG\"\n"
                "if [ \"$1\" = exec ]; then\n"
                "  count=$(grep -c '^exec app ' \"$DOCKER_LOG\" || true)\n"
                "  [ \"$count\" = \"$RESEED_FAIL_AT\" ] && [ \"$RESEED_FAIL_AT\" -ne 0 ] && exit 8\n"
                "  exit 0\n"
                "fi\n"
                "case \"$joined\" in *'npx playwright test '*) ;; *) exit 0 ;; esac\n"
                "spec=$(printf '%s' \"$joined\" | sed -n \"s/.*playwright test '\\([^']*\\)'.*/\\1/p\")\n"
                "out=$(printf '%s' \"$joined\" | sed -n \"s/.*--output '\\([^']*\\)'.*/\\1/p\")\n"
                "[ -n \"$out\" ] || out=test-results\n"
                "case \"$out\" in test-results|test-results/*) ;; *) exit 99 ;; esac\n"
                "mkdir -p \"$out\"\n"
                "printf '%s' \"$spec\" > \"$out/marker.txt\"\n"
                "[ \"$spec\" = \"$FAIL_SPEC\" ] && exit 7\n"
                "exit 0\n",
                encoding="utf-8",
            )
            docker_stub.chmod(0o755)
            log = root / "docker.log"
            summary = root / "summary.md"
            env = dict(os.environ)
            env.update(
                PATH=f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                DOCKER_LOG=str(log),
                FAIL_SPEC=fail_spec,
                RESEED_FAIL_AT=str(reseed_fail_at),
                GITHUB_STEP_SUMMARY=str(summary),
                GITHUB_OUTPUT=str(root / "output"),
                E2E_APP_CONTAINER="app",
                APP_PORT="8000",
                E2E_MAIL_PW_ARGS="",
                CI_CONTAINER_USER="1000:1000",
                E2E_SPEC_FILES=selection,
            )
            env.pop("BASH_ENV", None)
            prefix = 'FIXTURE_BIN="$(cd ../bin && pwd)"\nPATH="$FIXTURE_BIN:/usr/bin:/bin"\nexport PATH\n[ "$(command -v docker)" = "$FIXTURE_BIN/docker" ] || exit 99\n'
            replacements = {
                "${{ inputs.e2e-collect-spec-failures }}": "true" if collect else "false",
                "${{ inputs.e2e-seed-command }}": "seed",
                "${{ inputs.e2e-playwright-image }}": "fixture-image",
                "${{ inputs.frontend-path }}": "frontend",
                "${{ github.workspace }}": str(root).replace("\\", "/"),
                "${{ github.run_id }}": "fixture-run",
                "${{ github.run_attempt }}": "1",
            }
            regular = shell_body(step_body(E2E_JOB, "Playwright specs"))
            for source, destination in replacements.items():
                regular = regular.replace(source, destination)
            self.assertNotIn("${{", regular, "unrendered workflow expression in fixture")
            regular_script = root / "regular.sh"
            regular_script.write_text(prefix + regular, encoding="utf-8")
            result = subprocess.run(
                [CAPTURE_BASH, "--noprofile", "--norc", str(regular_script)],
                cwd=workdir, env=env, capture_output=True, text=True, check=False,
            )
            if run_quarantine:
                quarantine = shell_body(step_body(E2E_JOB, "Playwright quarantine specs"))
                for source, destination in replacements.items():
                    quarantine = quarantine.replace(source, destination)
                self.assertNotIn("${{", quarantine, "unrendered workflow expression in fixture")
                quarantine_script = root / "quarantine.sh"
                quarantine_script.write_text(prefix + quarantine, encoding="utf-8")
                subprocess.run(
                    [CAPTURE_BASH, "--noprofile", "--norc", str(quarantine_script)],
                    cwd=workdir, env=env, capture_output=True, text=True, check=False,
                )
            calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
            copied = workdir / "test-results"
            markers = {
                marker.parent.name: marker.read_text(encoding="utf-8")
                for marker in copied.glob("*/marker.txt")
            } if copied.exists() else {}
            return result, calls, markers


class WftCi41SpecSelectionTests(unittest.TestCase):
    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_isolated_inventory_is_excluded_from_regular_and_quarantine(self):
        files = (
            "tests/z.spec.js", "tests/a.spec.js", "tests/quarantine.spec.js",
            "tests/test-management-profiles.spec.js",
            "tests/nested/test-management-recovery.spec.js",
            "tests/test-management-quarantine.spec.js",
            "tests/test-managementish.spec.js",
        )
        result, calls, _ = WftCi38SpecFailureTests._run_regular(
            self, collect=True, spec_files=files, run_quarantine=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(WftCi38SpecFailureTests._spec_calls(calls), [
            "tests/a.spec.js", "tests/test-managementish.spec.js", "tests/z.spec.js",
            "tests/quarantine.spec.js",
        ])
        self.assertEqual(WftCi38SpecFailureTests._reseed_count(calls), 4)

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_isolated_explicit_selection_is_rejected_before_execution(self):
        for path in ("tests/test-management-profiles.spec.js",
                     "tests/nested/test-management-recovery.spec.js"):
            with self.subTest(path=path):
                result, calls, _ = WftCi38SpecFailureTests._run_regular(
                    self, collect=False, spec_files=(path,), selection=path,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("reserved for the isolated controller", result.stdout)
                self.assertEqual(calls, [])

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_isolated_only_inventory_fails_as_empty_regular_selection(self):
        result, calls, _ = WftCi38SpecFailureTests._run_regular(
            self, collect=False, spec_files=("tests/test-management-profiles.spec.js",),
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no non-quarantined spec files found", result.stdout)
        self.assertEqual(calls, [])

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_isolated_inventory_keeps_explicit_regular_failure_blocking(self):
        for fail_spec in ("", "tests/regular.spec.js"):
            with self.subTest(fail_spec=fail_spec):
                result, calls, _ = WftCi38SpecFailureTests._run_regular(
                    self, collect=False,
                    spec_files=("tests/regular.spec.js", "tests/test-management-profiles.spec.js"),
                    selection="tests/regular.spec.js", fail_spec=fail_spec,
                )
                self.assertEqual(result.returncode == 0, not fail_spec, result.stdout + result.stderr)
                self.assertEqual(WftCi38SpecFailureTests._spec_calls(calls), ["tests/regular.spec.js"])
                self.assertEqual(WftCi38SpecFailureTests._reseed_count(calls), 1)

    def test_input_defaults_to_full_suite_and_uses_environment_data(self):
        self.assertRegex(
            INPUTS_BLOCK,
            r"      e2e-spec-files:\n        description: '[^\n]+'\n        type: string\n        default: ''\n",
        )
        step = step_body(E2E_JOB, "Playwright specs")
        self.assertIn("E2E_SPEC_FILES: ${{ inputs.e2e-spec-files }}", step)
        self.assertNotIn("${{ inputs.e2e-spec-files }}", shell_body(step))

    @unittest.skipUnless(SPESIX_CI_PATH.is_file(), "optional sibling consumer integration")
    def test_spesix_exposes_selection_only_for_manual_dispatch(self):
        caller = SPESIX_CI_PATH.read_text(encoding="utf-8")
        dispatch = caller.split("  workflow_dispatch:\n", 1)[1].split(
            "\npermissions:", 1
        )[0]
        self.assertRegex(
            dispatch,
            r"      e2e-specs:\n        description: [^\n]+\n        required: false\n        type: string\n        default: ''",
        )
        self.assertIn("e2e-spec-files: ${{ inputs.e2e-specs }}", caller)
        self.assertEqual(
            len(re.findall(r"(?m)^\s+e2e-specs:\s*$", caller)),
            1,
            "the selection input must be declared only for workflow_dispatch",
        )

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_blank_selection_runs_the_complete_regular_suite(self):
        result, calls, _ = WftCi38SpecFailureTests._run_regular(
            self, collect=False, selection="  \n\t  "
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            WftCi38SpecFailureTests._spec_calls(calls),
            ["tests/first.spec.js", "tests/second.spec.js"],
        )

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_subset_is_nested_deduplicated_and_runs_in_discovery_order(self):
        result, calls, _ = WftCi38SpecFailureTests._run_regular(
            self,
            collect=False,
            spec_files=("tests/second.spec.js", "tests/nested/mobile.spec.js", "tests/first.spec.js"),
            selection="tests/nested/mobile.spec.js tests/first.spec.js tests/nested/mobile.spec.js",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            WftCi38SpecFailureTests._spec_calls(calls),
            ["tests/first.spec.js", "tests/nested/mobile.spec.js"],
        )
        self.assertEqual(WftCi38SpecFailureTests._reseed_count(calls), 2)

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_invalid_unknown_quarantined_or_shell_like_selection_fails_before_reseed(self):
        invalid = (
            "tests/missing.spec.js",
            "tests/quarantine.spec.js",
            "/tests/first.spec.js",
            "tests/../first.spec.js",
            "tests/./first.spec.js",
            "tests/first.spec.js,,tests/second.spec.js",
            "tests/first.spec.js tests/missing.spec.js",
            "tests/*.spec.js",
            "tests/first.spec.js;touch /tmp/wft-ci-41-payload",
            "$(touch /tmp/wft-ci-41-payload)",
        )
        for selection in invalid:
            with self.subTest(selection=selection):
                result, calls, _ = WftCi38SpecFailureTests._run_regular(
                    self,
                    collect=True,
                    spec_files=("tests/first.spec.js", "tests/quarantine.spec.js"),
                    selection=selection,
                )
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(calls, [], "invalid selection must fail before reseeding or Playwright")

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_collection_continues_only_selected_files_after_selected_failure(self):
        result, calls, _ = WftCi38SpecFailureTests._run_regular(
            self, collect=True,
            spec_files=("tests/first.spec.js", "tests/second.spec.js", "tests/unselected.spec.js"),
            selection="tests/first.spec.js tests/second.spec.js",
            fail_spec="tests/first.spec.js",
        )
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(WftCi38SpecFailureTests._spec_calls(calls),
                         ["tests/first.spec.js", "tests/second.spec.js"])
        self.assertEqual(WftCi38SpecFailureTests._reseed_count(calls), 2)

    @unittest.skipIf(CAPTURE_BASH is None, "requires bash or Windows Git Bash")
    def test_selected_failure_remains_fatal_in_fail_fast_and_collection_modes(self):
        for collect in (False, True):
            with self.subTest(collect=collect):
                result, calls, _ = WftCi38SpecFailureTests._run_regular(
                    self,
                    collect=collect,
                    spec_files=("tests/first.spec.js", "tests/second.spec.js"),
                    selection="tests/second.spec.js",
                    fail_spec="tests/second.spec.js",
                )
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(
                    WftCi38SpecFailureTests._spec_calls(calls), ["tests/second.spec.js"]
                )
                self.assertEqual(WftCi38SpecFailureTests._reseed_count(calls), 1)


if __name__ == "__main__":
    unittest.main()
