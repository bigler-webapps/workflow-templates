"""Offline behavioral coverage for the release-contract-v1 composite producer."""
from __future__ import annotations

import base64
from contextlib import redirect_stdout, redirect_stderr
import hashlib
import io
import json
import shutil
import subprocess
import sys
import time
import traceback
import yaml
from unittest import mock
import os
from pathlib import Path
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_build
import release_manifest
from release_manifest import ReleaseIdentity, produce_image_manifest, release_image_tag

ROOT = Path(__file__).resolve().parents[2]
ACTION = ROOT / ".github" / "actions" / "publish-backend-image" / "action.yml"
SHA = "0123456789abcdef0123456789abcdef01234567"
IMAGE_NS = "ghcr.io/bigler-webapps/sample-backend"
FAKE_TOKEN = "synthetic-secret-token-must-not-leak"


def context(**overrides):
    result = {
        "RELEASE_CONTRACT": "v1",
        "RELEASE_IMAGE_NAMESPACE": IMAGE_NS,
        "RELEASE_WORKFLOW_REF": "bigler-webapps/sample-app/.github/workflows/release.yml@refs/heads/develop",
        "GITHUB_WORKFLOW_REF": "bigler-webapps/sample-app/.github/workflows/release.yml@refs/heads/develop",
        "GITHUB_REPOSITORY": "bigler-webapps/sample-app",
        "GITHUB_SHA": SHA,
        "GITHUB_REF": "refs/heads/develop",
        "GITHUB_RUN_ID": "123456",
        "GITHUB_RUN_ATTEMPT": "2",
        "GITHUB_ACTOR": "github-actions[bot]",
        "GITHUB_TOKEN": FAKE_TOKEN,
        "HRAM_ENGINE_READ_TOKEN": "synthetic-build-token",
        "BACKEND_DOCKERFILE": "backend/Dockerfile",
        "BACKEND_BUILD_CONTEXT": ".",
        "GITHUB_OUTPUT": "",
    }
    result.update(overrides)
    return result


class CommandStub:
    def __init__(self, *, inspect=None, fail_at=None):
        self.calls = []
        self.inspect = {"digest": "sha256:" + "a" * 64} if inspect is None else inspect
        self.fail_at = fail_at

    def login_index(self):
        return next(index for index, call in enumerate(self.calls) if call[0][:2] == ["docker", "login"])

    def __call__(self, argv, *, env, timeout=release_build.TIMEOUT_SECONDS, capture=True, input_bytes=None):
        self.calls.append((list(argv), dict(env), timeout, capture, input_bytes))
        if self.fail_at == argv[:2]:
            raise release_build.ReleaseBuildError("command_failed")
        if argv[:2] == ["git", "rev-parse"]:
            return (SHA + "\n").encode("ascii")
        if argv[:2] == ["docker", "push"]:
            return getattr(self, "receipt", "sha256:" + "a" * 64).encode()
        if argv[:4] == ["docker", "buildx", "imagetools", "inspect"]:
            return json.dumps(dict({"name": argv[4]}, **self.inspect)).encode("ascii")
        return b""


class ReleaseBuildActionTests(unittest.TestCase):
    def test_hpc_tag_manifest_retention(self):
        action = yaml.safe_load(ACTION.read_text(encoding="utf-8"))
        release = next(step for step in action["runs"]["steps"] if step.get("id") == "release")
        snippet = release["run"][release["run"].index('if [[ "$GITHUB_REF"'):]
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("bash unavailable")
        for repo, ref, days in (
            ("bigler-webapps/hpc-bridge", "refs/tags/v1.2.3", "90"),
            ("bigler-webapps/hpc-bridge", "refs/tags/v0.0.0", "90"),
            ("bigler-webapps/hpc-bridge", "refs/heads/main", "90"),
            ("bigler-webapps/hpc-bridge", "refs/heads/develop", "7"),
            ("bigler-webapps/hpc-bridge", "refs/tags/v01.2.3", "7"),
            ("bigler-webapps/hpc-bridge", "refs/tags/v1.2.3-rc1", "7"),
            ("bigler-webapps/hpc-bridge", "refs/tags/v" + "1" * 128 + ".2.3", "7"),
            ("bigler-webapps/sample-app", "refs/tags/v1.2.3", "7"),
            ("other/hpc-bridge", "refs/tags/v1.2.3", "7"),
        ):
            with self.subTest(repo=repo, ref=ref), tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "out"
                out.write_text("", encoding="utf-8")
                result = subprocess.run([bash, "-c", snippet], env={
                    **({"SYSTEMROOT": os.environ["SYSTEMROOT"]} if os.name == "nt" else {}),
                    "GITHUB_REPOSITORY": repo, "GITHUB_REF": ref, "GITHUB_OUTPUT": str(out),
                    "PATH": os.environ.get("PATH", ""),
                }, capture_output=True, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(out.read_text(encoding="utf-8"), f"days={days}\n")

    def test_hpc_version_tag_identity_is_preserved_and_bound_to_expected_ref(self):
        ref = "refs/tags/v1.2.3"
        workflow_ref = "bigler-webapps/hpc-bridge/.github/workflows/release.yml@" + ref
        env = context(GITHUB_REPOSITORY="bigler-webapps/hpc-bridge", GITHUB_REF=ref,
                      GITHUB_WORKFLOW_REF=workflow_ref, RELEASE_WORKFLOW_REF=workflow_ref,
                      RELEASE_IMAGE_NAMESPACE="ghcr.io/bigler-webapps/hpc-bridge-backend")
        stub = CommandStub()
        _, raw = release_build.produce(env, output_dir=Path(tempfile.mkdtemp()) / "output", run=stub)
        identity = ReleaseIdentity(env["GITHUB_REPOSITORY"], SHA, ref, ".github/workflows/release.yml", 123456, 2)
        self.assertEqual(json.loads(raw)["source_ref"], ref)
        release_manifest.validate_manifest_structure(raw, expected=identity,
                                                     expected_image_namespace=env["RELEASE_IMAGE_NAMESPACE"])
        for other in ("refs/tags/v1.2.4", "refs/heads/main"):
            with self.subTest(ref=other), self.assertRaisesRegex(release_manifest.ManifestError, "release_identity_mismatch"):
                release_manifest.validate_manifest_structure(raw, expected=ReleaseIdentity(identity.repository, SHA, other, identity.workflow, 123456, 2),
                                                             expected_image_namespace=env["RELEASE_IMAGE_NAMESPACE"])

    def test_hpc_tag_ref_maximum_length_is_accepted(self):
        ref = "refs/tags/v" + "1" * 113 + ".2.3"
        self.assertEqual(len(ref), 128)
        workflow_ref = "bigler-webapps/hpc-bridge/.github/workflows/release.yml@" + ref
        env = context(GITHUB_REPOSITORY="bigler-webapps/hpc-bridge", GITHUB_REF=ref,
                      GITHUB_WORKFLOW_REF=workflow_ref, RELEASE_WORKFLOW_REF=workflow_ref,
                      RELEASE_IMAGE_NAMESPACE="ghcr.io/bigler-webapps/hpc-bridge-backend")
        identity, _ = release_build._identity(env, SHA)
        self.assertEqual(identity.ref, ref)
        self.assertTrue(release_manifest.valid_source_ref(identity.repository, identity.ref))
        self.assertTrue(release_image_tag(identity))

    def test_hpc_tag_ref_beyond_maximum_is_refused_before_commands(self):
        ref = "refs/tags/v" + "1" * 114 + ".2.3"
        self.assertEqual(len(ref), 129)
        workflow_ref = "bigler-webapps/hpc-bridge/.github/workflows/release.yml@" + ref
        env = context(GITHUB_REPOSITORY="bigler-webapps/hpc-bridge", GITHUB_REF=ref,
                      GITHUB_WORKFLOW_REF=workflow_ref, RELEASE_WORKFLOW_REF=workflow_ref,
                      RELEASE_IMAGE_NAMESPACE="ghcr.io/bigler-webapps/hpc-bridge-backend")
        stub = CommandStub()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            with self.assertRaisesRegex(release_build.ReleaseBuildError, "^source_ref_unsupported$"):
                release_build.produce(env, output_dir=output, run=stub)
            self.assertFalse(output.exists())
        self.assertEqual(stub.calls, [])
        self.assertFalse(release_manifest.valid_source_ref(env["GITHUB_REPOSITORY"], ref))
        identity = ReleaseIdentity(env["GITHUB_REPOSITORY"], SHA, ref, ".github/workflows/release.yml", 123456, 2)
        with self.assertRaisesRegex(release_manifest.ManifestError, "invalid_expected_ref"):
            release_image_tag(identity)

    def test_tag_refs_are_narrow_and_do_not_authorize_other_repositories(self):
        for repo, ref in (("bigler-webapps/sample-app", "refs/tags/v1.2.3"),
                          ("bigler-webapps/hpc-bridge", "refs/tags/main"),
                          ("bigler-webapps/hpc-bridge", "refs/tags/v1.2.3-extra"),
                          ("bigler-webapps/hpc-bridge", "refs/tags/v01.2.3")):
            with self.subTest(repo=repo, ref=ref):
                wf = repo + "/.github/workflows/release.yml@" + ref
                stub = CommandStub()
                output = Path(tempfile.mkdtemp()) / "output"
                with self.assertRaisesRegex(release_build.ReleaseBuildError, "source_ref_unsupported"):
                    release_build.produce(context(GITHUB_REPOSITORY=repo, GITHUB_REF=ref,
                                                  GITHUB_WORKFLOW_REF=wf, RELEASE_WORKFLOW_REF=wf), output_dir=output, run=stub)
                self.assertEqual(stub.calls, [])
                self.assertFalse(output.exists())

    def test_manifest_retention_and_public_contract(self):
        action = yaml.safe_load((ROOT / '.github/actions/publish-backend-image/action.yml').read_text(encoding='utf-8'))
        self.assertEqual(set(action['inputs']), {
            'release_contract', 'release_image_namespace', 'release_workflow_ref', 'release_additional_images',
            'image_tag', 'github_token', 'backend_dockerfile', 'backend_build_context', 'backend_target',
            'hram_engine_read_token', 'vite_survey_app_api_base_url',
            'vite_survey_app_site_slug', 'existing_image',
        })
        self.assertEqual({name: output['value'] for name, output in action['outputs'].items()}, {
            'image': '${{ steps.release.outputs.image || steps.publish.outputs.image }}',
            'manifest_path': '${{ steps.release.outputs.manifest_path }}',
            'artifact_name': '${{ steps.release.outputs.artifact_name }}',
            'artifact_id': '${{ steps.manifest_upload.outputs.artifact-id }}',
        })
        upload = next(step for step in action['runs']['steps'] if step.get('id') == 'manifest_upload')
        self.assertEqual(upload['with']['name'], '${{ steps.release.outputs.artifact_name }}')
        self.assertEqual(upload['with']['retention-days'], '${{ steps.release.outputs.days }}')
        release = next(step for step in action['runs']['steps'] if step.get('id') == 'release')
        start = release['run'].index("if [[ \"$GITHUB_REF\"")
        snippet = release['run'][start:]
        bash = shutil.which('bash')
        if bash is None:
            self.skipTest('bash unavailable')
        for ref, days in (('refs/heads/main', '90'), ('refs/heads/develop', '7'), ('refs/heads/ci-test/x', '7'),
                          ('refs/heads/main2', '7'), ('refs/tags/main', '7')):
            with self.subTest(ref=ref), tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / 'out'
                out.write_text('', encoding='utf-8')
                result = subprocess.run([bash, '-c', snippet], env={'GITHUB_REF': ref, 'GITHUB_OUTPUT': str(out),
                    **({"SYSTEMROOT": os.environ["SYSTEMROOT"]} if os.name == "nt" else {}),
                                        'PATH': os.environ.get('PATH', '')}, capture_output=True, check=False)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(out.read_text(encoding='utf-8'), 'days=' + days + '\n')

    def setUp(self):
        self.fixture = tempfile.TemporaryDirectory()
        self.old_cwd = Path.cwd()
        os.chdir(self.fixture.name)
        Path("backend").mkdir()
        Path("backend/Dockerfile").write_text("FROM scratch\nCOPY . /app\n", encoding="utf-8")

    def tearDown(self):
        os.chdir(self.old_cwd)
        self.fixture.cleanup()

    def test_pushed_tag_is_resolved_and_observed_digest_reaches_canonical_manifest(self):
        expected_digest = "sha256:" + "b" * 64
        stub = CommandStub(inspect={"digest": expected_digest})
        stub.receipt = expected_digest
        parent = Path(tempfile.mkdtemp())
        output = parent / "release-output"
        image, raw = release_build.produce(context(), output_dir=output, run=stub)
        identity = ReleaseIdentity("bigler-webapps/sample-app", SHA, "refs/heads/develop", ".github/workflows/release.yml", 123456, 2)
        tag = release_image_tag(identity)
        self.assertEqual(image, f"{IMAGE_NS}@{expected_digest}")
        self.assertEqual(json.loads(raw)["output"]["image"], image)
        self.assertEqual((output / "release.json").read_bytes(), raw)
        self.assertEqual((output / "image.txt").read_text(encoding="ascii"), image)
        docker = [call[0] for call in stub.calls if call[0][0] == "docker"]
        self.assertEqual([argv[:2] for argv in docker], [["docker", "login"], ["docker", "build"], ["docker", "push"], ["docker", "buildx"]])
        build, push, inspect = docker[1:]
        self.assertIn("--pull", build)
        self.assertEqual(build[build.index("-t") + 1], f"{IMAGE_NS}:{tag}")
        self.assertNotIn("tag", [argv[1] for argv in docker])
        self.assertEqual(push[2], f"{IMAGE_NS}:{tag}")
        self.assertEqual(inspect[4], f"{IMAGE_NS}:{tag}")
        self.assertEqual(stub.calls[stub.login_index()][4], FAKE_TOKEN.encode())
        self.assertEqual(stub.calls[-1][2], 30)

    def test_identity_and_malicious_inputs_fail_before_login_or_output_creation(self):
        cases = [
            {"GITHUB_SHA": "f" * 40},
            {"GITHUB_REF": "refs/pull/1/merge"},
            {"GITHUB_WORKFLOW_REF": "attacker/repo/.github/workflows/release.yml@refs/heads/develop", "RELEASE_WORKFLOW_REF": "attacker/repo/.github/workflows/release.yml@refs/heads/develop"},
            {"RELEASE_IMAGE_NAMESPACE": "ghcr.io/other-owner/sample-backend"},
            {"RELEASE_IMAGE_NAMESPACE": IMAGE_NS + ";touch"},
            {"BACKEND_DOCKERFILE": "../Dockerfile"},
            {"BACKEND_BUILD_CONTEXT": "backend\n--push"},
            {"BACKEND_BUILD_CONTEXT": "--help"},
            {"BACKEND_DOCKERFILE": "--file"},
            {"BACKEND_DOCKERFILE": ".env"},
            {"BACKEND_DOCKERFILE": ".env-dir/Dockerfile"},
            {"RELEASE_CONTRACT": "unknown"},
            {"EXISTING_IMAGE": "ghcr.io/old/backend:tag"},
            {"GITHUB_WORKFLOW_REF": "bigler-webapps/sample-app/.github/workflows/../bad.yml@refs/heads/develop", "RELEASE_WORKFLOW_REF": "bigler-webapps/sample-app/.github/workflows/../bad.yml@refs/heads/develop"},
        ]
        for override in cases:
            with self.subTest(override=override):
                parent = Path(tempfile.mkdtemp())
                output = parent / "never-created"
                stub = CommandStub()
                with self.assertRaises(release_build.ReleaseBuildError):
                    release_build.produce(context(**override), output_dir=output, run=stub)
                self.assertTrue(all(call[0][0] == "git" for call in stub.calls))
                self.assertFalse(any(call[0][0] == "docker" for call in stub.calls))
                self.assertFalse(output.exists())

    def test_missing_credentials_fail_before_registry_or_docker_commands(self):
        stub = CommandStub()
        env = context(GITHUB_TOKEN="")
        with self.assertRaisesRegex(release_build.ReleaseBuildError, "required_credential_missing"):
            release_build.produce(env, output_dir=Path(tempfile.mkdtemp()) / "output", run=stub)
        self.assertEqual(len(stub.calls), 1)

    def test_bad_or_missing_registry_metadata_fails_and_removes_output(self):
        for metadata in ({}, {"digest": "sha256:bad"}, {"digest": "sha256:" + "c" * 64, "name": "ghcr.io/other/backend:forged"}):
            with self.subTest(metadata=metadata):
                output = Path(tempfile.mkdtemp()) / "output"
                stub = CommandStub(inspect=metadata)
                with self.assertRaises(release_build.ReleaseBuildError):
                    release_build.produce(context(), output_dir=output, run=stub)
                self.assertFalse(output.exists())

    def test_command_failure_suppresses_raw_error_and_cleans_private_outputs(self):
        output = Path(tempfile.mkdtemp()) / "output"
        stub = CommandStub(fail_at=["docker", "push"])
        with self.assertRaisesRegex(release_build.ReleaseBuildError, "release_production_failed") as caught:
            release_build.produce(context(), output_dir=output, run=stub)
        self.assertNotIn(FAKE_TOKEN, str(caught.exception))
        self.assertFalse(output.exists())
        config_dir = stub.calls[stub.login_index()][1]["DOCKER_CONFIG"]
        self.assertFalse(Path(config_dir).exists())

    def test_inspect_output_is_bounded_and_manifest_has_no_secret(self):
        output = Path(tempfile.mkdtemp()) / "output"
        stub = CommandStub()
        image, raw = release_build.produce(context(), output_dir=output, run=stub)
        self.assertLessEqual(len(raw), 16 * 1024)
        self.assertNotIn(FAKE_TOKEN.encode(), raw)
        self.assertNotIn(b"synthetic-build-token", raw)
        for args, _, timeout, _, input_bytes in stub.calls:
            if args[:4] == ["docker", "buildx", "imagetools", "inspect"]:
                self.assertLessEqual(timeout, 30)
            if args[:2] != ["docker", "login"]:
                self.assertNotEqual(input_bytes, FAKE_TOKEN.encode())

    def test_composite_shell_upload_and_cleanup_wiring_is_explicit(self):
        action = ACTION.read_text(encoding="utf-8")
        self.assertIn("inputs.release_contract != ''", action)
        self.assertIn("python3 \"$ACTION_PATH/../../scripts/release_build.py\" --output-dir \"$OUTPUT_DIR\"", action)
        self.assertIn("actions/upload-artifact@65c4c4a1ddee5b72f698fdd19549f0f0fb45cf08", action)
        self.assertIn("if-no-files-found: error", action)
        self.assertIn("overwrite: false", action)
        self.assertIn("retention-days: ${{ steps.release.outputs.days }}", action)
        self.assertIn("always() && inputs.release_contract == 'v1'", action)
        self.assertIn("if: ${{ inputs.release_contract == '' }}", action)
        self.assertIn("printf 'image=%s:%s\\n' \"$PUBLISHED_IMAGE\" \"$IMAGE_TAG\"", action)
        self.assertIn("docker tag \"$EXISTING_IMAGE\"", action)


    def test_optional_build_token_and_registry_token_are_not_forwarded_unnecessarily(self):
        stub = CommandStub()
        with tempfile.TemporaryDirectory() as directory:
            release_build.produce(context(HRAM_ENGINE_READ_TOKEN=""), output_dir=Path(directory) / "output", run=stub)
        build = next(call for call in stub.calls if call[0][:2] == ["docker", "build"])
        self.assertNotIn("--secret", build[0])
        self.assertNotIn("GITHUB_TOKEN", build[1])
        for args, environment, _, _, _ in stub.calls[stub.login_index() + 1:]:
            self.assertNotIn("GITHUB_TOKEN", environment)
        self.assertFalse(Path(stub.calls[stub.login_index()][1]["DOCKER_CONFIG"]).exists())

    def test_actual_head_mismatch_and_build_failure_never_push(self):
        for failure in ("head", "build", "login", "push", "inspect"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                stub = CommandStub()
                def command(argv, **kwargs):
                    if failure == "head" and argv[0] == "git":
                        return b"f" * 40 + b"\n"
                    if argv[:2] == ["docker", failure] or (failure == "inspect" and argv[1] == "buildx"):
                        raise RuntimeError(FAKE_TOKEN)
                    return stub(argv, **kwargs)
                output = Path(directory) / "output"
                with self.assertRaises(Exception) as caught:
                    release_build.produce(context(), output_dir=output, run=command)
                rendered = "".join(traceback.format_exception(caught.exception))
                self.assertNotIn(FAKE_TOKEN, rendered)
                self.assertFalse(output.exists())
                if failure in ("head", "login", "build"):
                    self.assertFalse(any(call[0][:2] == ["docker", "push"] for call in stub.calls))
                for args, environment, _, _, _ in stub.calls:
                    if "DOCKER_CONFIG" in environment:
                        self.assertFalse(Path(environment["DOCKER_CONFIG"]).exists())

    def test_bounded_adapter_real_small_processes_and_sanitized_stderr(self):
        # Only local Python children: never Docker, registry, network or a server.
        environment = dict(os.environ)
        self.assertEqual(release_build._run([sys.executable, "-c", "print('ok')"], env=environment, timeout=3), b"ok\r\n" if os.name == "nt" else b"ok\n")
        # Only the sleeping child may hit the timeout; the others need time to start an interpreter.
        for program, expected, timeout, max_elapsed in [
            ("import sys; sys.stdout.buffer.write(b'x'*200000)", "registry_metadata_too_large", 10, None),
            ("import time; time.sleep(10)", "command_failed", 0.2, 8),
            ("import sys; sys.stderr.write('" + FAKE_TOKEN + "'); sys.exit(2)", "command_failed", 10, None),
        ]:
            with self.subTest(program=program):
                started = time.monotonic()
                with self.assertRaisesRegex(release_build.ReleaseBuildError, expected) as caught:
                    release_build._run([sys.executable, "-c", program], env=environment, timeout=timeout)
                if max_elapsed is not None:
                    self.assertLess(time.monotonic() - started, max_elapsed)
                self.assertNotIn(FAKE_TOKEN, "".join(traceback.format_exception(caught.exception)))

    def test_main_diagnostics_and_artifacts_never_echo_command_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            stdout, stderr = io.StringIO(), io.StringIO()
            stub = CommandStub(fail_at=["docker", "push"])
            with mock.patch.dict(os.environ, context(), clear=True), mock.patch.object(sys, "argv", ["release-build", "--output-dir", str(output)]), mock.patch.object(release_build, "produce", side_effect=RuntimeError(FAKE_TOKEN)), redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(release_build.main(), 1)
            self.assertEqual(stdout.getvalue(), "")
            self.assertEqual(stderr.getvalue(), "release-build failed: release_production_failed\n")
            self.assertFalse(output.exists())

    def test_credential_cleanup_failure_cannot_return_success(self):
        with tempfile.TemporaryDirectory() as directory:
            stub = CommandStub()
            output = Path(directory) / "output"
            original = shutil.rmtree
            failed = []
            def remove(path, *args, **kwargs):
                if Path(path).name.startswith("release-docker-"):
                    failed.append(Path(path))
                    raise OSError(FAKE_TOKEN)
                return original(path, *args, **kwargs)
            with mock.patch.object(release_build.shutil, "rmtree", side_effect=remove):
                with self.assertRaisesRegex(release_build.ReleaseBuildError, "credential_cleanup_failed") as caught:
                    release_build.produce(context(), output_dir=output, run=stub)
            self.assertNotIn(FAKE_TOKEN, "".join(traceback.format_exception(caught.exception)))
            self.assertFalse(output.exists())
            for path in failed:
                original(path)

    @unittest.skipUnless(os.name == "posix", "Real Bash composite harness runs on the Linux controller")
    def test_real_composite_shell_uses_installed_script_and_cleans_only_own_output(self):
        action = ACTION.read_text(encoding="utf-8")
        def shell_of(name):
            block = action.split("    - name: " + name + "\n", 1)[1].split("    - name:", 1)[0]
            raw = block.split("      run: |\n", 1)[1]
            return "\n".join(line[8:] for line in raw.splitlines())
        produce_shell = shell_of("Produce release-contract-v1 image and manifest")
        cleanup_shell = shell_of("Remove private release output directory")
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory); binary = base / "bin"; binary.mkdir()
            (base/"backend").mkdir(); (base/"backend/Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
            records = base / "commands.jsonl"
            fake = "#!/usr/bin/env python3\n" + '''import json,os,sys
from pathlib import Path
args=sys.argv[1:]
with open(RECORD_PATH,"a") as handle: handle.write(json.dumps([Path(sys.argv[0]).name,args])+"\\n")
if Path(sys.argv[0]).name=="git":
    if args[0]=="rev-parse": print(SOURCE_SHA)
elif args[0]=="push": print(args[1].split(":")[-1]+": digest: sha256:"+"d"*64+" size: 123")
elif args[:3]==["buildx","imagetools","inspect"]: print(json.dumps({"name":args[3],"digest":"sha256:"+"d"*64}))
'''
            fake = fake.replace("RECORD_PATH", repr(str(records))).replace("SOURCE_SHA", repr(SHA))
            for name in ("git", "docker"):
                path = binary / name; path.write_text(fake, encoding="utf-8"); path.chmod(0o700)
            (binary / "python3").symlink_to(sys.executable)
            environment = dict(os.environ, **context())
            environment.update(PATH=str(binary)+os.pathsep+os.environ["PATH"], RUNNER_TEMP=str(base), ACTION_PATH=str(ACTION.parent), GITHUB_OUTPUT=str(base/"outputs"), TEST_RECORD=str(records))
            unrelated = base / "release-build-preexisting"; unrelated.mkdir(); (unrelated / "keep").write_text("keep")
            environment["RELEASE_CONTRACT"] = "unsupported"
            unsupported = subprocess.run(["bash","-e","-c",produce_shell], env=environment, cwd=base, capture_output=True, timeout=5)
            self.assertNotEqual(unsupported.returncode, 0)
            self.assertEqual(list(base.glob("release-build.*")), [])
            environment["RELEASE_CONTRACT"] = "v1"
            result = subprocess.run(["bash", "-e", "-c", produce_shell], env=environment, cwd=base, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertNotIn(FAKE_TOKEN.encode(), result.stdout+result.stderr)
            outputs = dict(line.split("=",1) for line in (base/"outputs").read_text().splitlines())
            self.assertEqual(outputs["image"], IMAGE_NS+"@sha256:"+"d"*64)
            self.assertEqual(outputs["artifact_name"], "release-manifest-123456-2")
            self.assertEqual(json.loads(Path(outputs["manifest_path"]).read_bytes())["output"]["image"], outputs["image"])
            commands = [json.loads(line) for line in records.read_text().splitlines()]
            self.assertEqual([args[0] for name,args in commands if name=="docker"], ["login","build","push","buildx"])
            environment["PRIVATE_DIR"] = outputs["private_dir"]
            cleaned = subprocess.run(["bash","-e","-c",cleanup_shell], env=environment, cwd=base, capture_output=True, timeout=5)
            self.assertEqual(cleaned.returncode,0,cleaned.stderr.decode())
            self.assertFalse(Path(outputs["private_dir"]).exists())
            self.assertEqual((unrelated/"keep").read_text(),"keep")
            self.assertEqual(action.count("steps.release.outputs.manifest_path"),2)
            self.assertIn("steps.manifest_upload.outputs.artifact-id", action)
            # Parse actual action structure: comments/no-op text cannot satisfy wiring.
            definition = yaml.safe_load(action)
            steps = {step["id"]: step for step in definition["runs"]["steps"] if "id" in step}
            upload = steps["manifest_upload"]
            self.assertEqual(upload["uses"], "actions/upload-artifact@65c4c4a1ddee5b72f698fdd19549f0f0fb45cf08")
            self.assertNotIn("run", upload)
            self.assertEqual(upload["if"], "${{ inputs.release_contract == 'v1' }}")
            options = upload["with"]
            self.assertEqual(options["path"], "${{ steps.release.outputs.manifest_path }}")
            self.assertEqual(options["name"], "${{ steps.release.outputs.artifact_name }}")
            self.assertEqual(options["if-no-files-found"], "error")
            self.assertIs(options["overwrite"], False)
            self.assertEqual(options["retention-days"], "${{ steps.release.outputs.days }}")
            self.assertEqual(definition["outputs"]["image"]["value"], "${{ steps.release.outputs.image || steps.publish.outputs.image }}")
            expected_environment = {
                "RELEASE_CONTRACT":"release_contract", "RELEASE_IMAGE_NAMESPACE":"release_image_namespace",
                "RELEASE_WORKFLOW_REF":"release_workflow_ref", "RELEASE_ADDITIONAL_IMAGES":"release_additional_images",
                "GITHUB_TOKEN":"github_token",
                "BACKEND_DOCKERFILE":"backend_dockerfile", "BACKEND_BUILD_CONTEXT":"backend_build_context",
                "HRAM_ENGINE_READ_TOKEN":"hram_engine_read_token", "EXISTING_IMAGE":"existing_image",
                "VITE_SURVEY_APP_API_BASE_URL":"vite_survey_app_api_base_url",
                "VITE_SURVEY_APP_SITE_SLUG":"vite_survey_app_site_slug"}
            self.assertEqual(steps["release"]["env"], dict({key:"${{ inputs."+value+" }}" for key,value in expected_environment.items()}, ACTION_PATH="${{ github.action_path }}"))
            self.assertEqual(definition["outputs"]["artifact_id"]["value"], "${{ steps.manifest_upload.outputs.artifact-id }}")
            self.assertEqual(definition["outputs"]["manifest_path"]["value"], options["path"])
            cleanup = definition["runs"]["steps"][2]
            self.assertEqual(cleanup["if"], "${{ always() && inputs.release_contract == 'v1' }}")
            self.assertEqual(cleanup["env"]["PRIVATE_DIR"], "${{ steps.release.outputs.private_dir }}")



    def test_credentials_reach_only_their_necessary_command(self):
        stub = CommandStub()
        with tempfile.TemporaryDirectory() as directory:
            image, raw = release_build.produce(context(UNRELATED_RUNTIME_SECRET="fake-unrelated-runtime"), output_dir=Path(directory)/"output", run=stub)
        for args, environment, _, _, stdin in stub.calls:
            self.assertNotIn("GITHUB_TOKEN", environment)
            self.assertNotIn("UNRELATED_RUNTIME_SECRET", environment)
            if args[:2] == ["docker", "build"]:
                self.assertEqual(environment.get("HRAM_ENGINE_READ_TOKEN"), "synthetic-build-token")
                self.assertIn("id=hram_engine_token,env=HRAM_ENGINE_READ_TOKEN", args)
            else:
                self.assertNotIn("HRAM_ENGINE_READ_TOKEN", environment)
            self.assertEqual(stdin, FAKE_TOKEN.encode() if args[:2] == ["docker", "login"] else None)
            self.assertNotIn(FAKE_TOKEN, " ".join(args))
        self.assertNotIn(FAKE_TOKEN.encode(), raw)
        self.assertNotIn(b"fake-unrelated-runtime", raw)


    def test_private_build_control_forces_secret_exclusions_after_source_negations(self):
        Path(".dockerignore").write_text("node_modules\n!.env*\n", encoding="utf-8")
        source = Path("backend/Dockerfile").read_bytes()
        stub = CommandStub()
        seen = []
        def command(args, **kwargs):
            if args[:2] == ["docker","build"]:
                control = Path(args[args.index("-f")+1])
                self.assertEqual(control.read_bytes(), source + f"ENV APP_GIT_SHA={SHA}\n".encode())
                rules = Path(str(control)+".dockerignore").read_text(encoding="utf-8").splitlines()
                self.assertEqual(rules[:2], ["node_modules", "!.env*"])
                self.assertEqual(rules[-16:], [".env*", "**/.env*", ".ssh", "**/.ssh", ".secrets", "**/.secrets", "*.pem", "**/*.pem", "*.key", "**/*.key", "id_rsa*", "**/id_rsa*", "id_ed25519*", "**/id_ed25519*", ".git", "**/.git"])
                self.assertIn("**/.env*", rules[2:])
                self.assertIn("**/*.key", rules[2:])
                seen.append(control)
            return stub(args, **kwargs)
        with tempfile.TemporaryDirectory() as directory:
            release_build.produce(context(VITE_SURVEY_APP_API_BASE_URL="https://example.org", VITE_SURVEY_APP_SITE_SLUG="demo"), output_dir=Path(directory)/"output", run=command)
        self.assertEqual(len(seen),1)
        self.assertFalse(seen[0].exists())
        build = next(call for call in stub.calls if call[0][:2]==["docker","build"])
        args, environment = build[:2]
        names = [args[i + 1] for i, arg in enumerate(args) if arg == "--build-arg"]
        self.assertEqual(names, ["VITE_SURVEY_APP_API_BASE_URL", "VITE_SURVEY_APP_SITE_SLUG"])
        self.assertEqual([environment[name] for name in names], ["https://example.org", "demo"])
        self.assertNotRegex(" ".join(environment), r"(?i)licen[cs]e")
        for command_args, child_env, *_ in stub.calls:
            if command_args[:2] != ["docker", "build"]:
                self.assertTrue(set(names).isdisjoint(child_env))
        self.assertEqual(Path(".dockerignore").read_text(), "node_modules\n!.env*\n")


class ReleaseComposeLabelTests(unittest.TestCase):
    """The primary image carries the compose file of its environment, read from the verified commit."""

    def setUp(self):
        self.fixture = tempfile.TemporaryDirectory()
        self.old_cwd = Path.cwd()
        os.chdir(self.fixture.name)
        Path("backend").mkdir()
        Path("backend/Dockerfile").write_text("FROM scratch\n", encoding="utf-8")

    def tearDown(self):
        os.chdir(self.old_cwd)
        self.fixture.cleanup()

    def build(self, content, *, mode="100644", kind="blob", **overrides):
        stub = CommandStub()
        asked = []

        def command(argv, **kwargs):
            if argv[:2] == ["git", "ls-tree"]:
                asked.append(argv[-1])
                return b"" if content is None else f"{mode} {kind} {'1' * 40}\t{argv[-1]}\n".encode("ascii")
            if argv[:2] == ["git", "cat-file"]:
                self.assertEqual(argv[-1], f"{SHA}:{asked[-1]}")
                return content
            return stub(argv, **kwargs)

        with tempfile.TemporaryDirectory() as directory:
            release_build.produce(context(**overrides), output_dir=Path(directory) / "output", run=command)
        argv = next(call[0] for call in stub.calls if call[0][:2] == ["docker", "build"])
        labels = dict(argv[i + 1].split("=", 1) for i, value in enumerate(argv) if value == "--label")
        prefix = "io.bigler.webapps.compose"
        return asked, {name[len(prefix):]: value for name, value in labels.items() if name.startswith(prefix)}

    def test_the_file_of_the_ref_environment_is_labelled_byte_for_byte(self):
        content = b"services: {}\r\n# exact bytes\n"
        for ref, environment in (("refs/heads/develop", "staging"), ("refs/heads/main", "production")):
            workflow = "bigler-webapps/sample-app/.github/workflows/release.yml@" + ref
            with self.subTest(ref=ref):
                asked, labels = self.build(
                    content, GITHUB_REF=ref, GITHUB_WORKFLOW_REF=workflow, RELEASE_WORKFLOW_REF=workflow)
                self.assertEqual(asked, [f"deploy/{environment}.prebuilt.compose.yml"])
                self.assertEqual(base64.b64decode(labels.pop("")), content)
                self.assertEqual(labels, {".sha256": hashlib.sha256(content).hexdigest(),
                                          ".environment": environment, ".source": SHA})

    def test_without_a_file_no_compose_label_is_set(self):
        self.assertEqual(self.build(None)[1], {})

    def test_a_release_tag_gives_the_production_file_and_another_ref_none(self):
        ref = "refs/tags/v1.2.3"
        workflow = "bigler-webapps/hpc-bridge/.github/workflows/release.yml@" + ref
        asked, labels = self.build(
            b"services: {}\n", GITHUB_REPOSITORY="bigler-webapps/hpc-bridge", GITHUB_REF=ref,
            GITHUB_WORKFLOW_REF=workflow, RELEASE_WORKFLOW_REF=workflow,
            RELEASE_IMAGE_NAMESPACE="ghcr.io/bigler-webapps/hpc-bridge-backend")
        self.assertEqual(asked, ["deploy/production.prebuilt.compose.yml"])
        self.assertEqual(labels[".environment"], "production")
        identity = ReleaseIdentity("bigler-webapps/sample-app", SHA, "refs/heads/feature",
                                   ".github/workflows/release.yml", 1, 1)
        self.assertIsNone(release_build._release_compose(identity, {}, lambda *a, **k: self.fail("git was asked")))

    def test_symlink_non_blob_empty_oversize_and_non_utf8_are_refused(self):
        for content, changes in ((b"x", {"mode": "120000"}), (b"x", {"mode": "040000", "kind": "tree"}),
                                 (b"", {}), (b"x" * 65537, {}), (b"\xff", {})):
            with self.subTest(changes=changes, size=len(content)):
                with self.assertRaisesRegex(release_build.ReleaseBuildError, "^build_control_invalid$"):
                    self.build(content, **changes)


class StageDiagnosticsTests(unittest.TestCase):
    """A failed run names its stage and a fixed outcome class, never child output."""

    def setUp(self):
        self.fixture = tempfile.TemporaryDirectory()
        self.old_cwd = Path.cwd()
        os.chdir(self.fixture.name)
        Path("backend").mkdir()
        Path("backend/Dockerfile").write_text("FROM scratch\nCOPY . /app\n", encoding="utf-8")

    def tearDown(self):
        os.chdir(self.old_cwd)
        self.fixture.cleanup()

    def produce_with(self, command, **context_overrides):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(release_build.ReleaseBuildError) as caught:
                release_build.produce(context(**context_overrides), output_dir=Path(directory) / "output", run=command)
        return caught.exception

    def failing_command(self, argv_prefix, exception):
        stub = CommandStub()

        def command(argv, **kwargs):
            if argv[:2] == argv_prefix:
                raise exception
            return stub(argv, **kwargs)

        return command

    def test_each_docker_stage_is_named_with_the_outcome_class_of_its_command(self):
        stages = {
            "docker_login": ["docker", "login"],
            "docker_build": ["docker", "build"],
            "docker_push": ["docker", "push"],
            "docker_inspect": ["docker", "buildx"],
        }
        for stage, prefix in stages.items():
            for detail in ("exit_1", "exit_125", "timeout", "spawn_failed"):
                with self.subTest(stage=stage, detail=detail):
                    failure = release_build.ReleaseBuildError("command_failed", detail=detail)
                    error = self.produce_with(self.failing_command(prefix, failure))
                    self.assertEqual(str(error), "release_production_failed")
                    self.assertEqual((error.stage, error.detail), (stage, detail))

    def test_build_control_and_manifest_stages_are_named(self):
        with mock.patch.object(release_build, "_prepare_build_control",
                               side_effect=release_build.ReleaseBuildError("build_control_invalid")):
            error = self.produce_with(CommandStub())
        self.assertEqual((str(error), error.stage, error.detail), ("release_production_failed", "build_control", None))
        with mock.patch.object(release_build, "produce_image_manifest", side_effect=ValueError(FAKE_TOKEN)):
            error = self.produce_with(CommandStub())
        self.assertEqual((str(error), error.stage, error.detail), ("release_production_failed", "manifest", None))
        # An invalid digest is rejected by the manifest producer after the inspect command succeeded.
        error = self.produce_with(CommandStub(inspect={"digest": "not-a-digest"}))
        self.assertEqual((str(error), error.stage, error.detail), ("release_production_failed", "manifest", None))
        # A failing inspect command that raises a plain exception keeps the inspect stage and has no detail.
        error = self.produce_with(self.failing_command(["docker", "buildx"], RuntimeError(FAKE_TOKEN)))
        self.assertEqual((error.stage, error.detail), ("docker_inspect", None))
        # An error that already carries a detail at the build-control stage keeps it.
        with mock.patch.object(release_build, "_prepare_build_control",
                               side_effect=release_build.ReleaseBuildError("command_failed", detail="timeout")):
            error = self.produce_with(CommandStub())
        self.assertEqual((error.stage, error.detail), ("build_control", "timeout"))

    def test_real_child_commands_map_to_exactly_the_fixed_outcome_classes(self):
        environment = dict(os.environ)
        cases = [
            ([sys.executable, "-c", "import sys; sys.stderr.write('" + FAKE_TOKEN + "'); sys.exit(2)"], 5, "exit_2"),
            ([sys.executable, "-c", "import time; time.sleep(10)"], 0.2, "timeout"),
            ([sys.executable, "-c", "import sys; sys.exit(255)"], 5, "exit_255"),
            ([os.path.join(tempfile.gettempdir(), "no-such-binary-for-release-build")], 5, "spawn_failed"),
        ]
        for argv, timeout, detail in cases:
            with self.subTest(detail=detail), self.assertRaises(release_build.ReleaseBuildError) as caught:
                release_build._run(argv, env=environment, timeout=timeout)
            self.assertEqual(str(caught.exception), "command_failed")
            self.assertEqual(caught.exception.detail, detail)
            self.assertNotIn(FAKE_TOKEN, "".join(traceback.format_exception(caught.exception)))
        with self.assertRaises(release_build.ReleaseBuildError) as caught:
            release_build._run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'x'*200000)"],
                               env=environment, timeout=5)
        self.assertEqual((str(caught.exception), caught.exception.detail),
                         ("registry_metadata_too_large", "output_overflow"))
        # Only an exit code in 0..255 is ever reported.
        self.assertEqual(release_build._exit_detail(2), "exit_2")
        for value in (-9, 256, True, None, "2"):
            self.assertIsNone(release_build._exit_detail(value))

    def test_diagnostic_vocabulary_is_closed(self):
        for kwargs in ({"stage": "evil"}, {"stage": ""}, {"detail": "boom"}, {"detail": "exit_256"},
                       {"detail": "exit_-1"}, {"detail": "exit_01"}, {"detail": 5}, {"detail": FAKE_TOKEN}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError) as caught:
                release_build.ReleaseBuildError("release_production_failed", **kwargs)
            self.assertNotIn(FAKE_TOKEN, str(caught.exception))
        for stage in ("build_control", "docker_login", "docker_build", "docker_push", "docker_inspect", "manifest"):
            self.assertEqual(release_build.ReleaseBuildError("x", stage=stage).stage, stage)
        for detail in ("exit_0", "exit_255", "timeout", "spawn_failed", "output_overflow", "reader_failed",
                       "registry_refused", "network_or_timeout", "registry_server_error", "rate_limited"):
            self.assertEqual(release_build.ReleaseBuildError("x", detail=detail).detail, detail)

    def test_main_prints_only_whitelisted_suffixes_and_never_child_output(self):
        def run_main(side_effect):
            stdout, stderr = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, context(), clear=True), \
                    mock.patch.object(sys, "argv", ["release-build", "--output-dir", "unused"]), \
                    mock.patch.object(release_build, "produce", side_effect=side_effect), \
                    redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(release_build.main(), 1)
            self.assertEqual(stdout.getvalue(), "")
            return stderr.getvalue()

        failed = release_build.ReleaseBuildError("release_production_failed", stage="docker_build", detail="exit_1")
        self.assertEqual(run_main(failed), "release-build failed: release_production_failed stage=docker_build detail=exit_1\n")
        no_detail = release_build.ReleaseBuildError("release_production_failed", stage="manifest")
        self.assertEqual(run_main(no_detail), "release-build failed: release_production_failed stage=manifest\n")
        # Every other code keeps its exact line, even when it carries a stage or detail.
        other = release_build.ReleaseBuildError("source_identity_invalid", stage="docker_login", detail="timeout")
        self.assertEqual(run_main(other), "release-build failed: source_identity_invalid\n")
        # A non-producer exception never adds a suffix and never echoes its text.
        self.assertEqual(run_main(RuntimeError(FAKE_TOKEN)), "release-build failed: release_production_failed\n")

    def run_main_with(self, command):
        """Run the real main() with produce() driven by `command` and return (stdout, stderr)."""
        original = release_build.produce

        def produce(env, *, output_dir):
            return original(env, output_dir=output_dir, run=command)

        stdout, stderr = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.dict(os.environ, context(), clear=True), \
                mock.patch.object(sys, "argv", ["release-build", "--output-dir", str(Path(directory) / "out")]), \
                mock.patch.object(release_build, "produce", side_effect=produce), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(release_build.main(), 1)
        return stdout.getvalue(), stderr.getvalue()

    def test_every_stage_reaches_stderr_exactly_and_never_leaks_child_output(self):
        docker = {
            "docker_login": ["docker", "login"],
            "docker_build": ["docker", "build"],
            "docker_push": ["docker", "push"],
            "docker_inspect": ["docker", "buildx"],
        }
        for stage, prefix in docker.items():
            for exception, expected in (
                (RuntimeError(FAKE_TOKEN), ""),
                (release_build.ReleaseBuildError("command_failed", detail="exit_7"), " detail=exit_7"),
            ):
                with self.subTest(stage=stage, exception=type(exception).__name__):
                    stdout, stderr = self.run_main_with(self.failing_command(prefix, exception))
                    self.assertNotIn(FAKE_TOKEN, stdout + stderr)
                    self.assertEqual(
                        stderr, f"release-build failed: release_production_failed stage={stage}{expected}\n")
        with self.subTest(stage="build_control"):
            patcher = mock.patch.object(release_build, "_prepare_build_control",
                                        side_effect=RuntimeError(FAKE_TOKEN))
            with patcher:
                stdout, stderr = self.run_main_with(CommandStub())
            self.assertNotIn(FAKE_TOKEN, stdout + stderr)
            self.assertEqual(stderr, "release-build failed: release_production_failed stage=build_control\n")
        with self.subTest(stage="manifest"):
            patcher = mock.patch.object(release_build, "produce_image_manifest",
                                        side_effect=release_build.ReleaseBuildError("command_failed", detail="exit_9"))
            with patcher:
                stdout, stderr = self.run_main_with(CommandStub())
            self.assertNotIn(FAKE_TOKEN, stdout + stderr)
            self.assertEqual(stderr, "release-build failed: release_production_failed stage=manifest detail=exit_9\n")

    def test_reader_failure_and_io_errors_on_a_running_child_have_the_right_class(self):
        class FakeProcess:
            returncode = 0

            def __init__(self, *, read_error=False, communicate_error=None):
                self.read_error, self.communicate_error = read_error, communicate_error
                outer = self

                class Stream:
                    def read(self, count):
                        if outer.read_error:
                            raise OSError(FAKE_TOKEN)
                        return b""

                    def close(self):
                        pass

                self.stdout = Stream()
                self.stdin = None

            def communicate(self, input=None, timeout=None):
                if self.communicate_error is not None:
                    raise self.communicate_error
                return b"", b""

            def wait(self, timeout=None):
                return 0

            def poll(self):
                return 0

            def kill(self):
                pass

        environment = dict(os.environ)
        with mock.patch.object(release_build.subprocess, "Popen", return_value=FakeProcess(read_error=True)):
            with self.assertRaises(release_build.ReleaseBuildError) as caught:
                release_build._run(["docker", "inspect"], env=environment)
        self.assertEqual((str(caught.exception), caught.exception.detail), ("command_failed", "reader_failed"))
        # A broken pipe while writing to a RUNNING child is not a spawn failure.
        broken = FakeProcess(communicate_error=BrokenPipeError(FAKE_TOKEN))
        with mock.patch.object(release_build.subprocess, "Popen", return_value=broken):
            with self.assertRaises(release_build.ReleaseBuildError) as caught:
                release_build._run(["docker", "login"], env=environment, capture=False, input_bytes=b"x")
        self.assertEqual((str(caught.exception), caught.exception.detail), ("command_failed", None))
        self.assertNotIn(FAKE_TOKEN, "".join(traceback.format_exception(caught.exception)))


PUSH_MARKER = "ghp_SyntheticPushOutputMarker0123456789"
PUSH_PROGRESS = (f"The push refers to repository [ghcr.io/o/timeout-backend]\n{PUSH_MARKER}\n"
                 "5f70bf18a086: Preparing\n5f70bf18a086: Pushing [=====>    ]  503MB/1.2GB\n")


def run_with_child(program, argv, *, wrap_stdout=None, **kwargs):
    """Run the real `_run` with a local Python child in place of the Docker CLI."""
    real_popen = subprocess.Popen

    def popen(_, **options):
        process = real_popen([sys.executable, "-c", program], **options)
        if wrap_stdout:
            process.stdout = wrap_stdout(process.stdout)
        return process

    with mock.patch.object(release_build.subprocess, "Popen", side_effect=popen):
        return release_build._run(argv, **kwargs)


class PushFailureClassTests(unittest.TestCase):
    """A failed push is classed by its error line; the push output itself never leaves `_run`."""

    def run_child(self, program, *, argv=("docker", "push", IMAGE_NS + ":tag"), timeout=30, **kwargs):
        return run_with_child(program, list(argv), env=dict(os.environ), timeout=timeout, capture=False, **kwargs)

    def test_only_one_receipt_line_of_the_pushed_tag_is_accepted(self):
        digest = "sha256:" + "a" * 64
        line = f"tag: digest: {digest} size: 123\n"
        cases = {
            line: digest,
            "layer: Pushed\n" + line + "WARNING: printed late\n": digest,
            "": "",
            line.replace("tag:", "other:"): "",
            line.replace(" size: 123", ""): "",
            line.replace("a" * 64, "a" * 63): "",
            line + line: "",
        }
        for output, expected in cases.items():
            with self.subTest(output=output):
                self.assertEqual(self.run_child(f"import sys; sys.stdout.write({output!r})"), expected.encode())

    def failed_detail(self, output, *, stream="stderr", **kwargs):
        # Not assertRaises: it drops the traceback, whose frames are checked here.
        try:
            self.run_child(f"import sys; sys.{stream}.write({output!r}); sys.exit(1)", **kwargs)
        except release_build.ReleaseBuildError as error:
            self.assertEqual(str(error), "command_failed")
            self.assertNotIn(PUSH_MARKER, "".join(traceback.format_exception(error)))
            frames = [frame for frame, _ in traceback.walk_tb(error.__traceback__) if frame.f_code.co_name == "_run"]
            self.assertEqual(len(frames), 1)
            self.assertEqual(frames[0].f_locals["tail"], b"")
            self.assertNotIn(PUSH_MARKER, repr(frames[0].f_locals))
            return error.detail
        self.fail("the push did not fail")

    def test_each_class_is_recognised_from_docker_and_ghcr_error_lines(self):
        url = "https://ghcr.io/v2/o/x-backend"
        cases = {
            "registry_refused": (
                "denied: permission_denied: write_package",
                "denied: installation not allowed to Create organization package",
                "unauthorized: unauthenticated: User cannot be authenticated with the token provided.",
                "denied: requested access to the resource is denied",
                "error from registry: denied",
                "no basic auth credentials",
                f"unexpected status from HEAD request to {url}/blobs/sha256:ab: 403 Forbidden",
                "failed to authorize: failed to fetch oauth token: unexpected status: 401 Unauthorized",
            ),
            "network_or_timeout": (
                f'Get "{url}/": net/http: TLS handshake timeout',
                f'Get "{url}/": dial tcp 140.82.121.34:443: i/o timeout',
                f'Get "{url}/": dial tcp: lookup ghcr.io on 127.0.0.53:53: no such host',
                "write tcp 10.1.0.4:40002->140.82.112.33:443: write: broken pipe",
                "read tcp 10.1.0.4:53066->140.82.112.33:443: read: connection reset by peer",
                f'Get "{url}/": context deadline exceeded (Client.Timeout exceeded while awaiting headers)',
                f'Patch "{url}/blobs/upload/1?_state={PUSH_MARKER}": EOF',
            ),
            "registry_server_error": (
                "received unexpected HTTP status: 500 Internal Server Error",
                "received unexpected HTTP status: 502 Bad Gateway",
                f"unexpected status from PUT request to {url}/manifests/v1: 503 Service Unavailable",
                "received unexpected HTTP status: 504 Gateway Time-out",
            ),
            "rate_limited": (
                "toomanyrequests: retry-after: 1ms, allowed: 44000/minute",
                "received unexpected HTTP status: 429 Too Many Requests",
                # Matches the 5xx class too: the rate limit takes precedence.
                "toomanyrequests: 503 Service Unavailable",
            ),
        }
        for detail, lines in cases.items():
            for line in lines:
                with self.subTest(line=line):
                    self.assertEqual(self.failed_detail(PUSH_PROGRESS + line + "\n"), detail)
        self.assertEqual(self.failed_detail("denied: permission_denied\n", stream="stdout"), "registry_refused")

    def test_unknown_wording_names_and_progress_lines_keep_the_exit_code(self):
        for line in (
            "",
            "unknown blob",
            "write /var/lib/docker/tmp/layer: no space left on device",
            "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?",
            "permission denied while trying to connect to the Docker daemon socket: dial unix "
            "/var/run/docker.sock: connect: permission denied",
            'error during connect: Post "http://%2Fvar%2Frun%2Fdocker.sock/v1.45/images/x/push": EOF',
            "5f70bf18a086: Retrying in 5 seconds",
            "5f70bf18a086: Pushing [==>  ]  503MB/1.2GB",
            "5f70bf18a086: Mounted from o/unauthorized-denied-503-backend",
            "tag does not exist: ghcr.io/o/toomanyrequests:v1",
            "The push refers to repository [ghcr.io/o/timeout-backend]",
            # Only the last line is the error: an earlier matching line must not select a class.
            "denied: permission_denied: write_package\nunknown blob",
        ):
            with self.subTest(line=line):
                self.assertEqual(self.failed_detail(f"{PUSH_MARKER}\n{line}\n"), "exit_1")
        # Only a push is read; every other command keeps its output discarded.
        self.assertEqual(self.failed_detail("denied: x\n", argv=("docker", "build", ".")), "exit_1")

    def test_large_output_is_drained_and_only_a_bounded_tail_is_classed(self):
        def program(exit_code):
            return ("import sys\n"
                    "for _ in range(2000): sys.stdout.write('5f70bf18a086: Waiting\\n' * 40)\n"
                    "sys.stdout.flush()\n"
                    "sys.stderr.write('denied: permission_denied: write_package\\n')\n"
                    f"sys.exit({exit_code})")

        with mock.patch.object(release_build, "_push_detail", wraps=release_build._push_detail) as classify:
            self.assertEqual(self.run_child(program(0)), b"")
            classify.assert_not_called()
            with self.assertRaises(release_build.ReleaseBuildError) as caught:
                self.run_child(program(1))
        self.assertEqual(caught.exception.detail, "registry_refused")
        self.assertEqual(len(classify.call_args.args[0]), release_build.MAX_PUSH_TAIL_BYTES)

    def test_consecutive_failed_reads_keep_draining_and_fall_back_to_the_exit_code(self):
        class FlakyStream:
            def __init__(self, stream):
                self.stream, self.failures_left = stream, 5

            def read1(self, count):
                if self.failures_left:
                    self.failures_left -= 1
                    raise OSError(PUSH_MARKER)
                return self.stream.read1(count)

            def close(self):
                self.stream.close()

        program = ("import sys\n"
                   "sys.stderr.write('denied: x\\n' * 100000)\n"
                   "sys.exit({})")
        self.assertEqual(self.run_child(program.format(0), wrap_stdout=FlakyStream), b"")
        with self.assertRaises(release_build.ReleaseBuildError) as caught:
            self.run_child(program.format(1), wrap_stdout=FlakyStream)
        self.assertEqual(caught.exception.detail, "exit_1")

    def test_a_pipe_held_open_after_exit_does_not_fail_a_successful_push(self):
        program = ("import subprocess, sys\n"
                   "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(4)'], "
                   f"stdout=sys.stdout, stderr=sys.stderr, cwd={tempfile.gettempdir()!r})\n")
        self.assertEqual(self.run_child(program), b"")

    def test_a_pipe_held_open_after_exit_still_classes_a_failed_push(self):
        program = ("import subprocess, sys\n"
                   "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(4)'], "
                   f"stdout=sys.stdout, stderr=sys.stderr, cwd={tempfile.gettempdir()!r})\n"
                   "sys.stderr.write('denied: x\\n')\n"
                   "sys.exit(1)")
        with self.assertRaises(release_build.ReleaseBuildError) as caught:
            self.run_child(program)
        self.assertEqual(caught.exception.detail, "registry_refused")

    def test_the_time_limit_still_reports_timeout(self):
        program = "import sys, time; sys.stderr.write('denied: x\\n'); sys.stderr.flush(); time.sleep(10)"
        with self.assertRaises(release_build.ReleaseBuildError) as caught:
            self.run_child(program, timeout=1)
        self.assertEqual(caught.exception.detail, "timeout")

    def release_both_images(self, root, *, failing=None):
        """Run main() for two images, every push through the real `_run`; return (code, stdout, stderr)."""
        java_ns = "ghcr.io/bigler-webapps/sample-java-backend"
        spec = [{"key": "java", "namespace": java_ns, "dockerfile": "java_backend/Dockerfile",
                 "context": "java_backend"}]
        namespaces = {"main": IMAGE_NS, "additional": java_ns}
        stub, original = CommandStub(), release_build.produce
        child_env = dict(os.environ)  # The Python child needs the real OS environment to start.

        def command(argv, **kwargs):
            if argv[:2] != ["docker", "push"]:
                return stub(argv, **kwargs)
            code = int(argv[2].rsplit(":", 1)[0] == namespaces.get(failing))
            program = (f"import sys; print({PUSH_MARKER!r}, flush=True); "
                       f"sys.stderr.write('denied: {PUSH_MARKER}\\n'); sys.stderr.flush(); "
                       f"sys.exit({code}) if {code} else print('{argv[2].rsplit(':', 1)[1]}: digest: sha256:'+'a'*64+' size: 123')")
            return run_with_child(program, argv, **dict(kwargs, env=child_env))

        def produce(env, *, output_dir):
            return original(env, output_dir=output_dir, run=command)

        for name in ("backend", "java_backend"):
            (root / name).mkdir()
            (root / name / "Dockerfile").write_text("FROM scratch\nCOPY . /app\n", encoding="utf-8")
        stdout, stderr = io.StringIO(), io.StringIO()
        old_cwd = Path.cwd()
        os.chdir(root)
        try:
            with mock.patch.dict(os.environ, context(RELEASE_ADDITIONAL_IMAGES=json.dumps(spec)), clear=True), \
                    mock.patch.object(sys, "argv", ["release-build", "--output-dir", str(root / "out")]), \
                    mock.patch.object(release_build, "produce", side_effect=produce), \
                    redirect_stdout(stdout), redirect_stderr(stderr):
                code = release_build.main()
        finally:
            os.chdir(old_cwd)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_both_image_kinds_report_the_class_and_the_output_reaches_no_log_or_file(self):
        failure = "release-build failed: release_production_failed stage=docker_push detail=registry_refused\n"
        for failing, expected in (("main", (1, "", failure)), ("additional", (1, "", failure)),
                                  (None, (0, "", ""))):
            with self.subTest(failing=failing), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                self.assertEqual(self.release_both_images(root, failing=failing), expected)
                self.assertEqual((root / "out" / "release.json").exists(), failing is None)
                for path in root.rglob("*"):
                    if path.is_file():
                        self.assertNotIn(PUSH_MARKER.encode(), path.read_bytes())


if __name__ == "__main__":
    unittest.main()
