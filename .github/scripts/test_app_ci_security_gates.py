"""Structural regression tests for app-ci's opt-in security gates (WFT-CI-23).

Run with: python .github/scripts/test_app_ci_security_gates.py

These are structural checks against the live workflow text, plus one live
bandit run proving the gate can actually fail (not just parse).

WFT-CI-23's original "unchanged caller sees an identical `security` job"
criterion NO LONGER HOLDS, and that is deliberate: WM-TAKE-8 found pip-audit
had been a silent no-op on the self-hosted runners (bare `pip` exiting 127,
swallowed), so every caller now gets a `setup-python` step and a pip-audit
that actually runs. What the `ci-test/<ID>` dispatch proves today is that --
not that callers are unaffected.

Structural tests cannot see the failure class that took the fleet down for
~2h (d8fc8e6): these read the YAML, they never ask GitHub to parse it. They
passed throughout that outage. `test_no_expression_syntax_in_workflow_call_
input_descriptions` (7a4a024) is the narrow guard for that one bug; a live
dispatch remains the only real proof.
"""

from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = (ROOT / ".github/workflows/app-ci.yml").read_text(encoding="utf-8")

# Job-scoped, same idiom as test_pnpm_action_setup_dest.py: `security` sits
# between `backend` and `frontend`, so slicing between those two headers
# captures exactly its body and nothing from a neighbouring job.
SECURITY_JOB = CI_WORKFLOW.split("\n  security:\n", 1)[1].split("\n  frontend:\n", 1)[0]

AUDIT_STEP_NAME = "- name: pip-audit (image dependencies)"


def audit_step(job_text):
    return job_text.split(AUDIT_STEP_NAME, 1)[1].split("\n      - name:", 1)[0]


class WftCi23StructuralTests(unittest.TestCase):
    def assert_audit_step_cannot_be_ignored(self, job_text):
        """An audit that did not run must fail the job in both modes (WFT-CI-74):
        no `continue-on-error` on step or job, the job keeps only its opt-out
        gate, and the step's one condition makes it run after a failed step."""
        self.assertEqual(
            re.findall(r"(?m)^    (?:continue-on-error|if):.*$", job_text),
            ["    if: ${{ inputs.run-security }}"],
        )
        step = audit_step(job_text)
        self.assertNotRegex(step, r"(?m)^        continue-on-error:")
        self.assertEqual(re.findall(r"(?m)^        if:.*$", step), ["        if: ${{ !cancelled() }}"])

    def assert_audit_is_the_last_step(self, job_text):
        steps = re.findall(r"(?m)^      (- .*)$", job_text)
        self.assertEqual(steps[-1], AUDIT_STEP_NAME)

    def test_pip_audit_step_cannot_be_ignored(self):
        self.assert_audit_step_cannot_be_ignored(SECURITY_JOB)

    def test_assertion_fails_if_the_job_or_the_step_condition_can_ignore_the_audit(self):
        job_gate = "    if: ${{ inputs.run-security }}"
        for old, new in (
            (job_gate, job_gate + "\n    continue-on-error: true"),
            (job_gate, "    if: ${{ inputs.run-security && github.event_name == 'push' }}"),
            ("if: ${{ !cancelled() }}", "if: ${{ success() }}"),
        ):
            with self.subTest(new=new):
                mutated = SECURITY_JOB.replace(old, new, 1)
                self.assertNotEqual(mutated, SECURITY_JOB, "fixture setup: replacement did not match live text")
                with self.assertRaises(AssertionError):
                    self.assert_audit_step_cannot_be_ignored(mutated)

    def test_pip_audit_is_the_last_step_of_the_job(self):
        self.assert_audit_is_the_last_step(SECURITY_JOB)
        with self.assertRaises(AssertionError):
            self.assert_audit_is_the_last_step(SECURITY_JOB + "\n      - name: Later step\n        run: true")

    def test_assertion_fails_if_continue_on_error_comes_back(self):
        mutated = SECURITY_JOB.replace(
            AUDIT_STEP_NAME, AUDIT_STEP_NAME + "\n        continue-on-error: true", 1
        )
        self.assertNotEqual(mutated, SECURITY_JOB, "fixture setup: replacement did not match live text")
        with self.assertRaises(AssertionError):
            self.assert_audit_step_cannot_be_ignored(mutated)

    def test_pip_audit_step_is_configured_from_the_environment_only(self):
        """The script also runs outside Actions, and an expression inside a
        run block this long would exceed the expression length limit."""
        step = audit_step(SECURITY_JOB)
        environment, script = step.split("        run: |\n", 1)
        for line in (
            "PIP_AUDIT_BLOCKING: ${{ inputs.pip-audit-blocking }}",
            "PIP_AUDIT_DOCKERFILE: ${{ inputs.dockerfile }}",
            "PIP_AUDIT_BUILD_CONTEXT: ${{ inputs.build-context }}",
            "HRAM_ENGINE_READ_TOKEN: ${{ secrets.HRAM_ENGINE_READ_TOKEN }}",
            "VITE_APP_MUI_LICENSE_KEY: ${{ secrets.VITE_APP_MUI_LICENSE_KEY }}",
        ):
            self.assertIn(line, environment)
        self.assertNotIn("${{", script)

    def test_string_input_defaults_match_spec(self):
        """Reviewer R3: a silent default drift on the string inputs wouldn't
        be caught by the boolean-only check below."""
        inputs_block = CI_WORKFLOW.split("workflow_call:\n    inputs:\n", 1)[1]
        for name, expected_default in (
            ("bandit-path", "'backend'"),
            ("bandit-config", "''"),
            ("ruff-path", "'backend'"),
            ("security-python-version", "'3.12'"),
        ):
            match = re.search(
                rf"      {re.escape(name)}:\n(?:.*\n)*?        default: (?P<default>\S+)\n",
                inputs_block,
            )
            self.assertIsNotNone(match, f"{name} not found in workflow_call.inputs")
            assert match is not None
            self.assertEqual(match.group("default"), expected_default, f"{name} default drifted")

    def test_new_boolean_inputs_are_declared_as_booleans(self):
        """Reviewer R3: catch a boolean input silently declared as a string,
        which would make GitHub Actions treat it as truthy on any non-empty
        caller value instead of the intended true/false toggle."""
        inputs_block = CI_WORKFLOW.split("workflow_call:\n    inputs:\n", 1)[1]
        for name in ("pip-audit-blocking", "run-bandit", "run-ruff"):
            match = re.search(
                rf"      {name}:\n(?:.*\n)*?        type: (?P<type>\S+)\n",
                inputs_block,
            )
            self.assertIsNotNone(match, f"{name} not found in workflow_call.inputs")
            assert match is not None
            self.assertEqual(match.group("type"), "boolean", f"{name} must be type: boolean")

    def test_bandit_and_ruff_steps_are_gated_off_by_default(self):
        for step_name, input_name in (
            ("Static analysis (bandit)", "run-bandit"),
            ("Ruff", "run-ruff"),
        ):
            step = re.search(
                rf"^      - name: {re.escape(step_name)}\n        if: \$\{{\{{ inputs\.{input_name} \}}\}}\n",
                SECURITY_JOB,
                re.MULTILINE,
            )
            self.assertIsNotNone(step, f"{step_name} must be gated on inputs.{input_name}")

    def test_setup_python_runs_before_pip_audit_and_is_not_gated(self):
        """WM-TAKE-8 reversed WFT-CI-23's gating, deliberately.

        Gated on run-bandit/run-ruff and placed BELOW pip-audit, the setup step
        left pip-audit resolving a bare `pip` against the runner's ambient
        Python. The self-hosted netcup runners have none: the step exited 127,
        and every caller on the default `pip-audit-blocking: false` swallowed it
        through continue-on-error, so the dependency audit reported green while
        doing nothing. Both halves are the contract -- unconditional AND ahead
        of pip-audit -- because either alone still leaves the audit depending on
        something the runner may not have.
        """
        setup_name = "- name: Set up Python for the security tooling"
        setup = SECURITY_JOB.index(setup_name)
        audit = SECURITY_JOB.index(AUDIT_STEP_NAME)
        self.assertLess(setup, audit, "setup-python must precede pip-audit")

        block = SECURITY_JOB[setup:audit].split("\n      - name:", 1)[0]
        self.assertIn("uses: actions/setup-python@", block)
        gates = [ln for ln in block.splitlines() if ln.strip().startswith("if:")]
        self.assertEqual(gates, [], "setup-python must carry no `if:` gate")

    def test_pip_audit_never_invokes_a_bare_pip(self):
        """The 127 itself: `pip install pip-audit` with no pip on PATH.

        Checked over the whole security job, not just the one step, so a bare
        `pip` reintroduced anywhere in it fails here too.
        """
        self.assertEqual(
            self._bare_pip_lines(SECURITY_JOB),
            [],
            "use `python -m pip install`, never a bare `pip` -- it is not on "
            "PATH on the self-hosted runners",
        )
        self.assertIn('"-m", "pip", "install"', audit_step(SECURITY_JOB))

    def test_assertion_fails_if_a_bare_pip_is_reintroduced(self):
        """Mutation test: prove the guard above actually fires."""
        mutated = SECURITY_JOB.replace(
            '[python, "-I", "-m", "pip", "install",', '["pip", "install",', 1
        )
        self.assertNotEqual(
            mutated, SECURITY_JOB, "fixture setup: replacement did not match live text"
        )
        self.assertNotEqual(
            self._bare_pip_lines(mutated), [], "guard would not have caught the 127"
        )

    @staticmethod
    def _bare_pip_lines(job_text):
        return [
            ln.strip()
            for ln in job_text.splitlines()
            if ln.strip().startswith("pip install")
            # The same as an argument list: "pip" as the program, not as a `-m` module.
            or re.search(r'(?<!"-m", )"pip", "install"', ln)
        ]

    def test_bandit_and_ruff_versions_are_pinned(self):
        self.assertIn("bandit==1.9.4", SECURITY_JOB)
        self.assertIn("ruff==0.15.20", SECURITY_JOB)

    def test_new_inputs_default_to_current_behaviour(self):
        inputs_block = CI_WORKFLOW.split("workflow_call:\n    inputs:\n", 1)[1]
        for name in (
            "pip-audit-blocking",
            "run-bandit",
            "run-ruff",
        ):
            match = re.search(
                rf"      {name}:\n(?:.*\n)*?        default: (?P<default>\S+)\n",
                inputs_block,
            )
            self.assertIsNotNone(match, f"{name} not found in workflow_call.inputs")
            assert match is not None
            self.assertEqual(match.group("default"), "false", f"{name} must default to false")

    def test_no_expression_syntax_in_workflow_call_input_descriptions(self):
        """Postmortem guard for d8fc8e6: WFT-CI-23 itself wrote a literal,
        empty `${{ }}` into two `description:` fields on `bandit-path` and
        `ruff-path` as prose explaining GitHub-expression interpolation.
        GitHub Actions parses `${{ }}` wherever it appears in the file,
        description text included, and an empty expression is a parse error
        -- this made app-ci.yml unresolvable for all nineteen `@main` callers
        for ~2h, caught during WM-TAKE-8 and fixed same-day. Scoped to the
        whole `workflow_call.inputs` block (not just the two fixed fields) so
        it also guards every future input description, not just this one."""
        inputs_block = CI_WORKFLOW.split("workflow_call:\n    inputs:\n", 1)[1].split(
            "\n    secrets:\n", 1
        )[0]
        self.assertNotIn(
            "${{",
            inputs_block,
            "a workflow_call input description contains a literal '${{' -- "
            "GitHub Actions evaluates expressions in description text too, and "
            "an empty/malformed one breaks workflow resolution for every caller",
        )

    def test_assertion_fails_if_a_description_reintroduces_expression_syntax(self):
        """Mutation check: reinstate the exact pre-fix text (d8fc8e6's diff)
        and confirm the guard above would have caught it."""
        mutated = CI_WORKFLOW.replace(
            "Reviewer R2: interpolated as a GitHub expression directly into a\n"
            "          shell command, same pre-existing pattern as inputs.frontend-path\n"
            "          elsewhere in this file",
            "Reviewer R2: interpolated via ${{ }} directly into a shell command,\n"
            "          same pre-existing pattern as inputs.frontend-path elsewhere in this\n"
            "          file",
            1,
        )
        self.assertNotEqual(mutated, CI_WORKFLOW, "fixture setup: replacement did not match live text")
        mutated_inputs_block = mutated.split("workflow_call:\n    inputs:\n", 1)[1].split(
            "\n    secrets:\n", 1
        )[0]
        self.assertIn("${{", mutated_inputs_block)

    def test_pnpm_action_setup_dest_fix_is_untouched(self):
        """This WO edits the same job neighbourhood as CI-21 (both live in
        app-ci.yml). Guard that CI-21's fix wasn't accidentally reverted
        while editing around it."""
        frontend_job = CI_WORKFLOW.split("\n  frontend:\n", 1)[1]
        self.assertIn("runner.temp }}/setup-pnpm", frontend_job)


class WftCi23BanditLiveMutationTest(unittest.TestCase):
    """Bandit is installed locally (1.9.4, matching the pin) -- prove the
    gate is a real gate, not decoration, by running it against a
    deliberately unsafe fixture and a clean one."""

    def _run_bandit(self, source):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "sample.py"
            target.write_text(source, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-m", "bandit", "-q", "-r", str(target)],
                capture_output=True,
                text=True,
            )
            return result.returncode

    def test_bandit_fails_on_a_known_unsafe_pattern(self):
        unsafe = "import subprocess\nsubprocess.call('ls ' + input(), shell=True)\n"
        self.assertNotEqual(self._run_bandit(unsafe), 0)

    def test_bandit_passes_on_a_clean_file(self):
        clean = "def add(a, b):\n    return a + b\n"
        self.assertEqual(self._run_bandit(clean), 0)


if __name__ == "__main__":
    unittest.main()
