"""Behaviour of app-ci's pip-audit step: what it audits and when it fails.

The Python heredoc is extracted from the workflow and executed in-process;
docker is faked at `subprocess.Popen` (an in-memory filesystem tar), venv, pip
and pip-audit at `subprocess.run`.

Run with: python -m pytest .github/scripts/test_app_ci_pip_audit_step.py
"""

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import textwrap
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = (ROOT / ".github/workflows/app-ci.yml").read_text(encoding="utf-8")
STEP = CI_WORKFLOW.split("- name: pip-audit (image dependencies)\n", 1)[1]
SCRIPT = textwrap.dedent(STEP.split("python -I - <<'PY'\n", 1)[1].split("\n          PY\n", 1)[0])

TOKEN = "synthetic-engine-value"
LICENCE = "synthetic-licence-value"
APP = ("backend/Dockerfile", "backend/requirements.txt")
SYSTEM = "usr/local/lib/python3.12/site-packages"
VENV = "opt/solver-venv/lib/python3.12/site-packages"


def metadata(name, version):
    return "Metadata-Version: 2.1\nName: %s\nVersion: %s\n\nDescription\n" % (name, version)


def installed(directory, name, version):
    return {"%s/%s-%s.dist-info/METADATA" % (directory, name, version): metadata(name, version)}


IMAGE = installed(SYSTEM, "Django", "6.1.4")


def installed_from(origin, name, version):
    """A distribution installed from a direct URL; `origin` is the PEP 610 info key."""
    files = installed(SYSTEM, name, version)
    files["%s/%s-%s.dist-info/direct_url.json" % (SYSTEM, name, version)] = json.dumps(
        {"url": "file:///src", origin: {}})
    return files


def image_tar(files, links):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for path, content in files.items():
            data = content.encode()
            member = tarfile.TarInfo(path)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
        for path, target in links.items():
            member = tarfile.TarInfo(path)
            member.type, member.linkname = tarfile.LNKTYPE, target
            archive.addfile(member)
    return stream.getvalue()


class FakeBuild:
    def __init__(self, stream, code):
        self.stdout, self.code = io.BytesIO(stream), code

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def wait(self):
        return self.code


class FakeTools:
    def __init__(self, files=IMAGE, links=(), vulnerable=(), skipped=(), fail=None, audit_code=None, omit=()):
        self.stream = image_tar(files, dict(links))
        self.vulnerable, self.skipped, self.fail = set(vulnerable), set(skipped), fail
        self.audit_code, self.omit = audit_code, set(omit)
        self.builds, self.runs, self.audits = [], [], []

    def popen(self, command, **options):
        self.builds.append((list(command), dict(options["env"])))
        if self.fail == "build":
            return FakeBuild(b"", 1)
        return FakeBuild(b"" if self.fail == "stream" else self.stream, 0)

    def run(self, command, **options):
        self.runs.append((list(command), dict(options.get("env") or os.environ)))
        if "pip_audit" in command:
            code = self._audit(command)
        else:
            code = int(self.fail == "install" and "install" in command)
        return subprocess.CompletedProcess(command, code)

    def _audit(self, command):
        if self.fail == "audit":
            return 1
        listing = Path(command[command.index("--requirement") + 1]).read_text(encoding="utf-8")
        pins = [tuple(line.split("==")) for line in listing.splitlines()]
        self.audits.append(pins)
        dependencies = []
        for name, version in pins:
            entry = {"name": name, "version": version, "vulns": []}
            if name in self.vulnerable:
                entry["vulns"].append({"id": "PYSEC-1", "aliases": ["CVE-1"], "fix_versions": ["9.0"]})
            if name in self.skipped:
                entry = {"name": name, "skip_reason": "not found on PyPI"}
            if name not in self.omit:
                dependencies.append(entry)
        report = Path(command[command.index("--output") + 1])
        report.write_text(json.dumps({"dependencies": dependencies}), encoding="utf-8")
        if self.audit_code is not None:
            return self.audit_code
        return 1 if self.vulnerable & {name for name, _ in pins} else 0


def run_step(tools, script=SCRIPT, blocking=False, present=APP, requirements="# none\n",
             dockerfile="backend/Dockerfile", context="."):
    environment = {
        "PIP_AUDIT_BLOCKING": "true" if blocking else "false",
        "PIP_AUDIT_DOCKERFILE": dockerfile,
        "PIP_AUDIT_BUILD_CONTEXT": context,
        "HRAM_ENGINE_READ_TOKEN": TOKEN,
        "VITE_APP_MUI_LICENSE_KEY": LICENCE,
        "RUNNER_TEMP": "",
    }
    output = io.StringIO()
    previous = os.getcwd()
    with tempfile.TemporaryDirectory() as app:
        for name in present:
            path = Path(app, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(requirements if path.name == "requirements.txt" else "placeholder\n", encoding="utf-8")
        os.chdir(app)
        try:
            with mock.patch.dict(os.environ, environment), mock.patch("subprocess.Popen", tools.popen), \
                    mock.patch("subprocess.run", tools.run), contextlib.redirect_stdout(output):
                try:
                    exec(compile(script, "pip_audit_step", "exec"), {"__name__": "__main__"})
                except SystemExit as done:
                    return done.code, output.getvalue()
        finally:
            os.chdir(previous)
    raise AssertionError("the step script did not exit")


def mutate(old, new):
    assert old in SCRIPT, "fixture setup: replacement did not match live text"
    return SCRIPT.replace(old, new, 1)


class RequiredGuaranteesTest(unittest.TestCase):
    def assert_exact_pin(self, script):
        tools = FakeTools()
        run_step(tools, script)
        installs = [command for command, _ in tools.runs if "install" in command]
        self.assertEqual(len(installs), 1)
        self.assertEqual(installs[0][-1], "pip-audit==2.10.1")

    def assert_failed_run_fails_in_both_modes(self, script):
        for blocking in (False, True):
            for failure in ("audit", "build", "stream"):
                code, output = run_step(FakeTools(fail=failure), script, blocking)
                self.assertEqual(code, 1, (blocking, failure, output))
                self.assertIn("::error title=pip-audit::the audit did not run completely", output)

    def assert_finding_only_warns_by_default(self, script):
        code, output = run_step(FakeTools(vulnerable=["django"]), script)
        self.assertEqual(code, 0, output)
        self.assertIn("::warning title=pip-audit::1 advisories:%0Adjango 6.1.4: PYSEC-1 (CVE-1)", output)

    def test_pip_audit_is_installed_at_an_exact_version(self):
        self.assert_exact_pin(SCRIPT)
        with self.assertRaises(AssertionError):
            self.assert_exact_pin(mutate('"pip-audit==2.10.1"', '"pip-audit"'))

    def test_failed_audit_run_or_build_fails_the_step_in_both_modes(self):
        self.assert_failed_run_fails_in_both_modes(SCRIPT)
        with self.assertRaises(AssertionError):
            self.assert_failed_run_fails_in_both_modes(
                mutate("return 1 if failure or (findings and blocking) else 0",
                       "return 1 if findings and blocking else 0"))

    def test_finding_only_warns_in_the_default_mode(self):
        self.assert_finding_only_warns_by_default(SCRIPT)
        with self.assertRaises(AssertionError):
            self.assert_finding_only_warns_by_default(
                mutate("failure or (findings and blocking)", "failure or findings"))

    def test_finding_fails_the_step_when_blocking(self):
        code, output = run_step(FakeTools(vulnerable=["django"]), blocking=True)
        self.assertEqual(code, 1, output)
        self.assertIn("::error title=pip-audit::1 advisories:%0Adjango 6.1.4", output)


class AuditedSetTest(unittest.TestCase):
    def test_the_final_stage_is_exported_without_a_tag(self):
        tools = FakeTools()
        run_step(tools)
        [(command, environment)] = tools.builds
        self.assertEqual(command, [
            "docker", "build", "--build-arg", "VITE_APP_MUI_LICENSE_KEY",
            "--secret", "id=hram_engine_token,env=HRAM_ENGINE_READ_TOKEN",
            "--output", "type=tar,dest=-", "-f", str(Path("backend/Dockerfile")), ".",
        ])
        self.assertEqual(environment["DOCKER_BUILDKIT"], "1")

    def test_a_custom_dockerfile_and_build_context_reach_docker(self):
        tools = FakeTools()
        code, output = run_step(tools, present=("docker/Prod.Dockerfile",),
                                dockerfile="docker/Prod.Dockerfile", context="services/api")
        self.assertEqual(code, 0, output)
        [(command, _)] = tools.builds
        self.assertEqual(command[-3:], ["-f", str(Path("docker/Prod.Dockerfile")), "services/api"])

    def test_local_private_and_second_environment_dependencies_are_audited(self):
        # A local project and a private package are not published releases; what they pulled in is.
        files = dict(IMAGE)
        files.update(installed_from("dir_info", "extraction", "0.1"))
        files.update(installed_from("vcs_info", "hram_engine", "2.12.0"))
        files.update(installed(SYSTEM, "shapely", "2.0"))
        files.update(installed(VENV, "Django", "5.0"))
        files.update(installed(SYSTEM + "/setuptools/_vendor", "vendored", "1.0"))
        files["usr/lib/python3/dist-packages/six-1.16.0.egg-info"] = metadata("six", "1.16.0")
        tools = FakeTools(files)
        code, output = run_step(tools)
        self.assertEqual(code, 0, output)
        self.assertEqual(tools.audits, [
            [("django", "5.0")], [("six", "1.16.0")], [("django", "6.1.4"), ("shapely", "2.0")]])
        self.assertIn("pip-audit: %s: 1 packages" % VENV, output)
        self.assertIn("pip-audit: 4 packages in total", output)
        self.assertIn("skipped by pip-audit): extraction, hram-engine", output)

    def test_two_versions_in_one_directory_and_hard_linked_metadata_are_audited(self):
        files = installed(SYSTEM, "pip", "24.0")
        files.update(installed("root/.cache/uv/archive-v0/abc", "pip", "25.0"))
        links = {SYSTEM + "/pip-25.0.dist-info/METADATA": "root/.cache/uv/archive-v0/abc/pip-25.0.dist-info/METADATA"}
        tools = FakeTools(files, links)
        code, output = run_step(tools)
        self.assertEqual(code, 0, output)
        self.assertEqual(sorted(tools.audits), [[("pip", "24.0")], [("pip", "25.0")]])

    def test_direct_url_and_skipped_distributions_are_named_in_the_notice(self):
        files = dict(IMAGE)
        files.update(installed_from("vcs_info", "hram_engine", "2.12.0"))
        files.update(installed(SYSTEM, "torch", "2.1.0+cpu"))
        tools = FakeTools(files, skipped=["torch"])
        code, output = run_step(tools)
        self.assertEqual(code, 0, output)
        self.assertEqual(tools.audits, [[("django", "6.1.4"), ("torch", "2.1.0+cpu")]])
        self.assertIn("::notice title=pip-audit::not audited (not a published release, or skipped by pip-audit):"
                      " hram-engine, torch", output)

    def test_missing_packages_or_dockerfile_fail_and_an_app_without_python_passes(self):
        for tools, present in (
            (FakeTools({"etc/hostname": "x"}), APP),
            (FakeTools({SYSTEM + "/broken.dist-info/RECORD": ""}), APP),
            (FakeTools(), ("backend/requirements.txt",)),
        ):
            code, output = run_step(tools, present=present)
            self.assertEqual(code, 1, output)
            self.assertEqual(tools.audits, [])
        tools = FakeTools()
        code, output = run_step(tools, present=())
        self.assertEqual(code, 0, output)
        self.assertIn("::notice title=pip-audit::no Dockerfile and no backend/requirements.txt", output)
        self.assertEqual(tools.builds, [])

    def test_wheel_file_installs_are_audited(self):
        files = installed_from("archive_info", "Django", "6.1.4")
        files.update(installed_from("archive_info", "requests", "2.0"))
        tools = FakeTools(files, vulnerable=["django"])
        code, output = run_step(tools, blocking=True, requirements="Django\nrequests\n")
        self.assertEqual(code, 1, output)
        self.assertEqual(tools.audits, [[("django", "6.1.4"), ("requests", "2.0")]])
        self.assertIn("::error title=pip-audit::1 advisories:%0Adjango 6.1.4", output)

    def test_vcs_and_local_directory_installs_are_named_but_not_audited(self):
        files = dict(IMAGE)
        files.update(installed_from("vcs_info", "hram_engine", "2.12.0"))
        files.update(installed_from("dir_info", "extraction", "0.1"))
        tools = FakeTools(files)
        code, output = run_step(
            tools, requirements="Django\nhram-engine @ git+https://example.org/engine.git\nextraction\n")
        self.assertEqual(code, 0, output)
        self.assertEqual(tools.audits, [[("django", "6.1.4")]])
        self.assertIn("skipped by pip-audit): extraction, hram-engine", output)

    def test_a_requirement_missing_from_the_image_fails_in_both_modes(self):
        # `pip install --target` leaves metadata outside site-packages; the base image still has pip.
        files = installed(SYSTEM, "pip", "25.0")
        files.update(installed("app/deps", "Django", "6.1.4"))
        requirements = "pip\nDjango>=6\nrequests[socks]==2.0  # pinned; see notes\n"
        for blocking in (False, True):
            tools = FakeTools(files)
            code, output = run_step(tools, blocking=blocking, requirements=requirements)
            self.assertEqual(code, 1, output)
            self.assertIn("the audit did not run completely: requirements missing from the image: django, requests",
                          output)
            self.assertEqual(tools.audits, [])

    def test_requirement_lines_without_a_checkable_name_are_not_required(self):
        requirements = (
            "# comment\n\n-r other.txt\n-e .\n--index-url https://example.org/simple\n"
            'pywin32==306 ; sys_platform == "win32"\nhttps://example.org/a.tar.gz\n'
            "git+https://example.org/repo.git\n./local\nvendor/package\nlocal-1.0-py3-none-any.whl\n"
            "DJANGO[argon2] == 6.1.4\n")
        code, output = run_step(FakeTools(), requirements=requirements)
        self.assertEqual(code, 0, output)

    def test_a_non_pep_440_version_is_named_and_the_rest_is_audited(self):
        files = dict(IMAGE)
        files["usr/lib/python3/dist-packages/distro_tool-1.1build1.egg-info"] = metadata("distro-tool", "1.1build1")
        tools = FakeTools(files)
        code, output = run_step(tools, requirements="distro-tool\n")
        self.assertEqual(code, 0, output)
        self.assertEqual(tools.audits, [[("django", "6.1.4")]])
        self.assertIn("skipped by pip-audit): distro-tool", output)


class BrokenAuditToolTest(unittest.TestCase):
    def test_unusable_pip_audit_runs_and_installs_fail_in_both_modes(self):
        for options, message in (
            ({"audit_code": 2}, "pip-audit failed with exit 2"),
            ({"audit_code": 1}, "pip-audit failed with exit 1"),
            ({"omit": ["django"]}, "pip-audit did not check: django"),
            ({"fail": "install"}, "could not install pip-audit==2.10.1"),
        ):
            for blocking in (False, True):
                code, output = run_step(FakeTools(**options), blocking=blocking)
                self.assertEqual(code, 1, (options, blocking, output))
                self.assertIn("the audit did not run completely: " + message, output)


class SecretTest(unittest.TestCase):
    def test_secrets_reach_only_the_docker_process_and_never_the_log(self):
        for failure in (None, "build", "audit"):
            tools = FakeTools(vulnerable=["django"], fail=failure)
            _, output = run_step(tools)
            self.assertNotIn(TOKEN, output)
            self.assertNotIn(LICENCE, output)
            [(command, environment)] = tools.builds
            self.assertNotIn(TOKEN, " ".join(command))
            self.assertNotIn(LICENCE, " ".join(command))
            self.assertEqual(environment["HRAM_ENGINE_READ_TOKEN"], TOKEN)
            self.assertEqual(environment["VITE_APP_MUI_LICENSE_KEY"], LICENCE)
            for command, environment in tools.runs:
                values = " ".join(command + list(environment.values()))
                self.assertNotIn(TOKEN, values)
                self.assertNotIn(LICENCE, values)


if __name__ == "__main__":
    unittest.main()
