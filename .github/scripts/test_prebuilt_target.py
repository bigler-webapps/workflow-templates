"""Offline behavioral tests for the target-only immutable image executor."""

from __future__ import annotations

from dataclasses import replace
import hashlib
import io
import builtins
import contextlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import prebuilt_target as pt
import release_manifest as rm


IDENTITY = rm.ReleaseIdentity(
    repository="bigler-webapps/sample-app", sha="0123456789abcdef0123456789abcdef01234567",
    ref="refs/heads/develop", workflow=".github/workflows/release.yml", run_id=123456, attempt=2,
)
NAMESPACE = "ghcr.io/bigler-webapps/sample-app-backend"
DIGEST = "sha256:" + "a" * 64
IMAGE = NAMESPACE + "@" + DIGEST
SIDECAR = "ghcr.io/library/postgres@sha256:" + "b" * 64
TAG = rm.release_image_tag(IDENTITY)


def registry_read(namespace, tag):
    return {"repository": namespace, "tag": tag, "digest": DIGEST}


class FakeExecutor:
    def __init__(self, *, config=None, ps=None, inspect=None, fail_at=None, hook=None, extra_project_ids=()):
        self.calls = []
        self.fail_at = fail_at
        self.hook = hook
        self.config = config if config is not None else {
            "services": {
                "web": {"image": IMAGE}, "worker": {"image": IMAGE}, "db": {"image": SIDECAR},
            },
        }
        self.ps = ps
        self.inspect = inspect
        self.activated = None
        self.inspected = []
        self.extra_project_ids = extra_project_ids
        self.inspect_suffix = b""
        self.image_commands = {}
        self.image_inspected = []
        self.image_labels = {}
        self.label_inspected = []
        self.image_suffix = b""

    def run(self, argv, *, cwd, env, timeout, capture=False):
        self.calls.append((argv, cwd, dict(env), timeout, capture))
        if "up" in argv:
            self.activated = Path(argv[argv.index("--file") + 1])
            self.inspected.clear()
        if self.hook:
            self.hook(argv)
        if self.fail_at and self.fail_at(argv):
            return pt._CommandResult(17, b"synthetic-secret-child-output")
        joined = " ".join(argv)
        if "config --format json" in joined:
            if "--env-file" in argv:
                data = json.dumps(self.config, separators=(",", ":")).encode()
            else:
                data = Path(argv[argv.index("--file") + 1]).read_bytes()
            return pt._CommandResult(0, data)
        if "ps --all --format json" in joined:
            rows = self.ps if self.ps is not None else [
                {"ID": "a" * 64, "Name": "sample-web-1", "Project": "sample", "Service": "web", "State": "running", "Health": "healthy", "Command": "synthetic-private-command", "ExitCode": 0},
                {"ID": "c" * 64, "Name": "sample-worker-1", "Project": "sample", "Service": "worker", "State": "running", "Health": "", "Command": "synthetic-private-command", "ExitCode": 0},
                {"ID": "d" * 64, "Name": "sample-db-1", "Project": "sample", "Service": "db", "State": "running", "Health": "healthy", "Command": "synthetic-private-command", "ExitCode": 0},
            ]
            if isinstance(rows, bytes):
                data = rows
            elif isinstance(rows, str):
                data = rows.encode()
            elif isinstance(rows, list):
                data = b"".join(json.dumps(row, separators=(",", ":")).encode() + b"\n" for row in rows)
            else:
                data = json.dumps(rows, separators=(",", ":")).encode()
            return pt._CommandResult(0, data)
        if "image" in argv and "inspect" in argv:
            if argv[-2] == "{{json .Config.Labels}}\n":
                self.label_inspected.append(argv[-1])
                labels = self.image_labels.get(argv[-1])
                if type(labels) is bytes:  # raw command output, for the framing cases
                    return pt._CommandResult(0, labels)
                return pt._CommandResult(0, json.dumps(labels).encode() + b"\n\n")
            self.image_inspected.append(argv[-1])
            entrypoint, cmd = self.image_commands.get(argv[-1], (["docker-entrypoint.sh"], ["serve", "--port=8000"]))
            return pt._CommandResult(0, (json.dumps(entrypoint) + "\n" + json.dumps(cmd) + "\n").encode() + self.image_suffix)
        if "inspect" in argv:
            self.inspected.append(argv[-1])
            service = "web" if argv[-1] == "a" * 64 else "worker" if argv[-1] == "c" * 64 else "db"
            values = self.inspect(service) if callable(self.inspect) else self.inspect
            values = values or (IMAGE if service in ("web", "worker") else SIDECAR,
                                "running", False, "healthy" if service != "worker" else None,
                                "sample", service)
            if len(values) == 6:
                values = (*values, cwd, str(self.activated))
            return pt._CommandResult(0, "".join(json.dumps(value) + "\n" for value in values).encode() + self.inspect_suffix)
        if argv[3] == "ps":
            data = "\n".join([*self.inspected, *self.extra_project_ids]).encode("ascii")
            return pt._CommandResult(0, data)
        return pt._CommandResult(0, b"")


class TargetFixture(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.object(pt.subprocess, "Popen", side_effect=AssertionError("real subprocess forbidden")).start()
        patch("socket.socket", side_effect=AssertionError("real socket forbidden")).start()
        # The managed Windows runner denies AppData temp ACL changes; keep the
        # disposable fixture under this writable checkout instead.
        self.temp = tempfile.TemporaryDirectory(dir=SCRIPT_DIR.parents[1] if os.name == "nt" else None)
        self.root = Path(self.temp.name)
        self.app = self.root / "application"
        self.job = self.root / "private-job"
        self.docker = self.root / "docker-config"
        self.tmp = self.root / "private-tmp"
        for path in (self.app, self.job, self.docker, self.tmp):
            path.mkdir(mode=0o700)
            if os.name != "nt":
                path.chmod(0o700)
        (self.app / "compose.yaml").write_text("services: {}\n", encoding="utf-8")
        self.control_hash = hashlib.sha256((self.app / "compose.yaml").read_bytes()).hexdigest()
        (self.job / "runtime-input.txt").write_text("synthetic=never-read\n", encoding="utf-8")
        (self.docker / "config.json").write_text('{"auths":{"ghcr.io":{}}}', encoding="utf-8")
        if os.name != "nt":
            (self.job / "runtime-input.txt").chmod(0o600)
            (self.app / "compose.yaml").chmod(0o644)
            (self.docker / "config.json").chmod(0o600)
        self.target = pt.TargetSpec(
            project_name="sample", environment="staging", application_dir=str(self.app),
            compose=(pt.ComposeControl("compose.yaml", self.control_hash),),
            image_services=("web", "worker"), sidecar_images=(("db", SIDECAR),),
            runtime_env_path=str(self.job / "runtime-input.txt"), docker_config_dir=str(self.docker),
            temporary_parent=str(self.tmp), migrate_service="web",
        )
        self.raw = rm.produce_image_manifest(
            IDENTITY, expected_namespace=NAMESPACE, pushed_tag=TAG, resolve_pushed_image=registry_read,
        )
        self.gate_root = self.root / "recovery-state"
        (self.gate_root / "gates" / "sample").mkdir(parents=True)
        self.write_gate("open")
        patch.object(pt, "_GATE_STATE_ROOT", self.gate_root).start()
        self.resolver_calls = []

        def resolver(namespace, tag):
            self.resolver_calls.append((namespace, tag))
            return registry_read(namespace, tag)
        self.resolver = resolver

    GATE_METADATA = '{"app":"sample","source":"main-prod","operation_id":"op-1","origin_run_id":"1","origin_attempt":"1","project":"sample"}'

    def write_gate(self, state="open", metadata=None, *, project="sample", raw=None):
        """The gate state file in the format of stack_recovery._write_startup_gate: state line, JSON line, newline; mode 0644."""
        directory = self.gate_root / "gates" / project
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "gate"
        path.write_bytes(raw if raw is not None else (state + "\n" + (metadata or self.GATE_METADATA) + "\n").encode("utf-8"))
        if os.name != "nt":
            path.chmod(0o644)
            directory.chmod(0o775)
        return path

    def tearDown(self):
        self.temp.cleanup()

    def execute(self, **kwargs):
        return pt.execute_image_deployment(
            kwargs.pop("raw_manifest", self.raw), expected_identity=kwargs.pop("expected_identity", IDENTITY),
            expected_image_namespace=kwargs.pop("expected_image_namespace", NAMESPACE),
            resolve_pushed_image=kwargs.pop("resolve_pushed_image", self.resolver),
            target=kwargs.pop("target", self.target), **kwargs,
        )

    def assert_private_temp_empty(self):
        self.assertEqual(list(self.tmp.iterdir()), [])

    def assert_retained_configuration(self, executor):
        configuration = executor.activated
        self.assertIsNotNone(configuration)
        self.assertEqual(configuration.parent.parent, self.tmp)
        self.assertEqual(list(configuration.parent.iterdir()), [configuration])
        self.assertEqual(json.loads(configuration.read_bytes()), executor.config)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(configuration.parent.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(configuration.stat().st_mode), 0o600)
            self.assertEqual(configuration.stat().st_uid, os.geteuid())
        return configuration


class RecoveryHookTests(TargetFixture):
    class Recovery:
        def __init__(self, events, answer=True, *, verify_raises=False, failed_raises=False):
            self.events, self.answer = events, answer
            self.verify_raises, self.failed_raises = verify_raises, failed_raises

        def admit(self):
            self.events.append("admit")
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

        def before_activate(self):
            self.events.append("before_activate")

        def verified(self, evidence):
            self.events.append(("verified", evidence))
            if self.verify_raises:
                raise RuntimeError("verify")

        def failed(self):
            self.events.append("failed")
            if self.failed_raises:
                raise RuntimeError("failed")

    def test_recovery_admitted_order_and_evidence(self):
        self.write_gate("blocked")
        events = []
        recovery = self.Recovery(events)
        executor = FakeExecutor(hook=lambda argv: events.append("up" if "up" in argv else
                                "inventory" if argv[3] == "ps" else "command"))
        result = self.execute(executor=executor, recovery=recovery)
        self.assertEqual(events.count("admit"), 1)
        self.assertLess(events.index("admit"), events.index("before_activate"))
        self.assertLess(events.index("before_activate"), events.index("up"))
        verified_index = next(i for i, event in enumerate(events)
                              if isinstance(event, tuple) and event[0] == "verified")
        command_events = ["up" if "up" in call[0] else
                          "inventory" if call[0][3] == "ps" else "command"
                          for call in executor.calls]
        command_positions = [i for i, event in enumerate(events)
                             if isinstance(event, str) and event in ("up", "inventory", "command")]
        self.assertEqual([events[i] for i in command_positions], command_events)
        inspections = [i for i, call in enumerate(executor.calls)
                       if "inspect" in call[0] and "image" not in call[0]]
        health = [i for i, call in enumerate(executor.calls)
                  if "ps" in call[0] and "--format" in call[0]]
        inventory = [i for i, call in enumerate(executor.calls) if call[0][3] == "ps"]
        self.assertEqual(len(inspections), 3)
        self.assertTrue(health)
        self.assertEqual(len(inventory), 1)
        for index in inspections + health + inventory:
            self.assertLess(command_positions[index], verified_index)
        self.assertEqual(events[-1], ("verified", {
            "project_name": "sample", "source_repository": IDENTITY.repository,
            "source_sha": IDENTITY.sha, "run_id": IDENTITY.run_id, "attempt": IDENTITY.attempt,
            "image_digest": DIGEST, "services": ["db", "web", "worker"],
            "one_shot_services": [],
        }))
        self.assertEqual((result.image, result.services, result.migrated), (IMAGE, ("db", "web", "worker"), True))
        self.assertTrue(any("pull" in call[0] for call in executor.calls))

    def test_production_blocked_never_asks_recovery(self):
        self.write_gate("blocked")
        events = []
        identity = replace(IDENTITY, ref="refs/heads/main")
        raw = rm.produce_image_manifest(
            identity, expected_namespace=NAMESPACE, pushed_tag=rm.release_image_tag(identity),
            resolve_pushed_image=registry_read)
        executor = FakeExecutor()
        with self.assertRaises(pt.PrebuiltTargetError) as raised:
            self.execute(raw_manifest=raw, expected_identity=identity,
                         target=replace(self.target, environment="production"),
                         executor=executor, recovery=self.Recovery(events))
        self.assertEqual(raised.exception.code, "startup_gate_blocked")
        self.assertEqual(events, [])
        self.assertFalse(any("pull" in call[0] or "up" in call[0] for call in executor.calls))

    def test_before_activate_exception_notifies_failure_without_up(self):
        self.write_gate("blocked")
        events = []
        recovery = self.Recovery(events)
        def fail_before_activate():
            events.append("before_activate")
            raise RuntimeError("activation")
        recovery.before_activate = fail_before_activate
        executor = FakeExecutor()
        with self.assertRaises(pt.PrebuiltTargetError) as raised:
            self.execute(executor=executor, recovery=recovery)
        # Unexpected exceptions map to execution_failed in the SDK.
        self.assertEqual(raised.exception.code, "execution_failed")
        self.assertEqual(events, ["admit", "before_activate", "failed"])
        self.assertFalse(any("up" in call[0] for call in executor.calls))

    def test_lock_close_failure_preserves_recovery_failure(self):
        self.write_gate("blocked")
        events = []
        executor = FakeExecutor(inspect=lambda s: (IMAGE if s != "db" else SIDECAR,
            "running", False, "unhealthy", "sample", s))
        real_open, real_close = os.open, os.close
        lock_fd, directory_fd = -101, -102
        def fake_open(path, flags, *args, **kwargs):
            if Path(path).parent == self.tmp and Path(path).is_dir():
                return directory_fd
            return real_open(path, flags, *args, **kwargs)
        def fake_close(fd):
            if fd == lock_fd:
                raise OSError("lock close")
            if fd != directory_fd:
                return real_close(fd)
        with patch.object(pt, "_lock_configurations", return_value=lock_fd), \
             patch.object(os, "O_DIRECTORY", 0, create=True), \
             patch.object(os, "O_NOFOLLOW", 0, create=True), \
             patch.object(os, "open", side_effect=fake_open), \
             patch.object(os, "close", side_effect=fake_close), \
             patch.object(os, "fsync"):
            with self.assertRaises(pt.PrebuiltTargetError) as raised:
                self.execute(executor=executor, recovery=self.Recovery(events))
        self.assertEqual(raised.exception.code, "container_unhealthy")
        self.assertEqual(events, ["admit", "before_activate", "failed"])

    def test_recovery_evidence_includes_sorted_exited_one_shot_services(self):
        self.write_gate("blocked")
        events = []
        rows = [
            {"ID": char * 64, "Name": f"sample-{service}-1", "Project": "sample",
             "Service": service, "State": "running" if service == "db" else "exited",
             "Health": "healthy" if service == "db" else "", "ExitCode": 0}
            for char, service in (("a", "web"), ("c", "worker"), ("d", "db"))
        ]
        executor = FakeExecutor(ps=rows, inspect=lambda service: (
            SIDECAR if service == "db" else IMAGE,
            "running" if service == "db" else "exited", False,
            "healthy" if service == "db" else None, "sample", service))
        self.execute(executor=executor, recovery=self.Recovery(events),
                     target=replace(self.target, migrate_service=None, one_shot_services=("worker", "web")))
        self.assertEqual(events[-1][0], "verified")
        self.assertEqual(events[-1][1]["one_shot_services"], ["web", "worker"])

    def test_pre_activation_failures_do_not_notify_recovery_failure(self):
        self.write_gate("blocked")
        for stage, fail_at, expected_events in (
            ("render", lambda argv: "config" in argv, []),
            ("pull", lambda argv: "pull" in argv, ["admit"]),
        ):
            with self.subTest(stage=stage):
                events = []
                with self.assertRaises(pt.PrebuiltTargetError) as raised:
                    self.execute(executor=FakeExecutor(fail_at=fail_at), recovery=self.Recovery(events))
                self.assertEqual(raised.exception.code, "command_failed")
                self.assertEqual(events, expected_events)

    def test_recovery_refused_or_missing(self):
        self.write_gate("blocked")
        for answer in ("absent", None, False, 1, "yes", RuntimeError("admit")):
            with self.subTest(answer=answer):
                events = []
                recovery = None if answer == "absent" else self.Recovery(events, answer)
                executor = FakeExecutor()
                with self.assertRaises(pt.PrebuiltTargetError) as raised:
                    self.execute(executor=executor, recovery=recovery)
                self.assertEqual(raised.exception.code, "startup_gate_blocked")
                self.assertEqual(events, [] if recovery is None else ["admit"])
                self.assertFalse(any("pull" in call[0] or "up" in call[0] for call in executor.calls))

    def test_recovery_failure_preserves_health_code(self):
        self.write_gate("blocked")
        for failed_raises in (False, True):
            with self.subTest(failed_raises=failed_raises):
                events = []
                recovery = self.Recovery(events, failed_raises=failed_raises)
                executor = FakeExecutor(inspect=lambda s: (IMAGE if s != "db" else SIDECAR,
                    "running", False, "unhealthy", "sample", s))
                with self.assertRaises(pt.PrebuiltTargetError) as raised:
                    self.execute(executor=executor, recovery=recovery)
                self.assertEqual(raised.exception.code, "container_unhealthy")
                self.assertEqual(events, ["admit", "before_activate", "failed"])

    def test_recovery_verified_exception_fails_deployment(self):
        self.write_gate("blocked")
        events = []
        with self.assertRaises(pt.PrebuiltTargetError) as raised:
            self.execute(executor=FakeExecutor(), recovery=self.Recovery(events, verify_raises=True))
        self.assertEqual(raised.exception.code, "recovery_completion_failed")
        self.assertEqual([event if isinstance(event, str) else event[0] for event in events],
                         ["admit", "before_activate", "verified", "failed"])

    def test_recovery_open_and_malformed_gates_are_inert(self):
        events = []
        recovery = self.Recovery(events)
        self.execute(executor=FakeExecutor(), recovery=recovery)
        self.assertEqual(events, [])
        self.write_gate(raw=b"invalid")
        with self.assertRaises(pt.PrebuiltTargetError) as raised:
            self.execute(executor=FakeExecutor(), recovery=recovery)
        self.assertEqual(raised.exception.code, "startup_gate_missing")
        self.assertEqual(events, [])


class PrebuiltTargetTests(TargetFixture):
    def test_falsey_explicit_executor_does_not_select_real_default(self):
        class Falsey(FakeExecutor):
            def __bool__(self): return False
        executor = Falsey()
        with patch.object(pt, '_SubprocessExecutor', side_effect=AssertionError('unexpected default')):
            result = self.execute(executor=executor)
        self.assertEqual(result.image, IMAGE)
        self.assertTrue(any('up' in call[0] for call in executor.calls))
        self.assert_retained_configuration(executor)

    def test_image_labels_of_unexpected_shape_stop_before_activation(self):
        for labels in (["traefik.enable"], "traefik.enable", {"traefik.enable": True}):
            with self.subTest(labels=labels):
                executor = FakeExecutor()
                executor.image_labels[IMAGE] = labels
                with self.assertRaisesRegex(pt.PrebuiltTargetError, "^command_metadata_invalid$"):
                    self.execute(executor=executor)
                self.assertIsNone(executor.activated)

    def test_image_label_output_that_cannot_be_read_stops_before_activation(self):
        for raw, code in ((b"", "command_metadata_invalid"), (b"null", "command_metadata_invalid"),
                          (b"{}\n\n\n", "command_metadata_invalid"), (b"{}\n{}\n", "command_metadata_invalid"),
                          (b"{\n", "command_metadata_invalid"),
                          (b'{"traefik.enable":"a","traefik.enable":"b"}\n', "command_metadata_duplicate")):
            with self.subTest(raw=raw):
                executor = FakeExecutor()
                executor.image_labels[IMAGE] = raw
                with self.assertRaisesRegex(pt.PrebuiltTargetError, f"^{code}$"):
                    self.execute(executor=executor)
                self.assertIsNone(executor.activated)

    def test_image_labels_leave_compose_labels_intact(self):
        executor = FakeExecutor()
        labels = {"traefik.enable": "true", "backup.volume": "data"}
        executor.config["services"]["web"]["labels"] = labels
        executor.image_labels[IMAGE] = {"com.docker.compose.project": "sample", "backup": "ok"}
        self.execute(executor=executor)
        self.assertEqual(json.loads(executor.activated.read_bytes())["services"]["web"]["labels"], labels)

    def test_success_uses_validated_digest_and_observed_services(self):
        executor = FakeExecutor()
        result = self.execute(executor=executor)
        self.assertEqual(result.image, IMAGE)
        self.assertEqual(result.services, ("db", "web", "worker"))
        self.assertEqual((result.source_repository, result.source_sha, result.run_id, result.attempt),
                         (IDENTITY.repository, IDENTITY.sha, IDENTITY.run_id, IDENTITY.attempt))
        self.assertTrue(result.migrated)
        self.assertEqual(self.resolver_calls, [(NAMESPACE, TAG)])
        self.assert_retained_configuration(executor)
        commands = [call[0] for call in executor.calls]
        up = next(command for command in commands if "up" in command)
        self.assertEqual(up[up.index("up"):],
                         ("up", "--detach", "--no-build", "--pull", "never", "--force-recreate", "--remove-orphans"))
        phases = ["inspect" if "inspect" in c else next(p for p in ("config", "pull", "up", "exec", "ps") if p in c) for c in commands]
        self.assertEqual(phases, ["config", "config", "pull", "inspect", "inspect", "up", "exec", "ps", "inspect", "inspect", "inspect", "ps"])
        self.assertEqual(commands[-1][3:], (
            "ps", "--all", "--quiet", "--no-trunc", "--filter", "label=com.docker.compose.project=sample",
        ))
        self.assertTrue(all(c[:3] == ("docker", "--host", "unix:///var/run/docker.sock") for c in commands))
        self.assertTrue(any("migrate" in command and "--noinput" in command for command in commands))
        self.assertTrue(all("build" not in command for command in commands if command is not up))
        for command, _, child_env, _, _ in executor.calls:
            keys = {"PATH", "HOME", "LANG", "LC_ALL", "DOCKER_CONFIG"}
            if "--env-file" not in command:
                keys.add("COMPOSE_DISABLE_ENV_FILE")
                self.assertEqual(child_env["COMPOSE_DISABLE_ENV_FILE"], "1")
            self.assertEqual(set(child_env), keys)
            self.assertEqual(child_env["DOCKER_CONFIG"], str(self.docker))

    def test_varied_release_identity_digest_and_service_are_not_constants(self):
        identity = replace(IDENTITY, repository="other/service", sha="f"*40, run_id=76543, attempt=7)
        namespace = "ghcr.io/other/service-backend"
        digest = "sha256:"+"c"*64
        image = namespace+"@"+digest
        tag = rm.release_image_tag(identity)
        def resolver(ns, release_tag):
            self.assertEqual((ns, release_tag), (namespace, tag))
            return {"repository": ns, "tag": release_tag, "digest": digest}
        raw = rm.produce_image_manifest(identity, expected_namespace=namespace,
            pushed_tag=tag, resolve_pushed_image=resolver)
        target = replace(self.target, image_services=("api",), sidecar_images=(), migrate_service=None)
        executor = FakeExecutor(config={"services": {"api": {"image": image}}},
            ps=[{"ID": "e"*64, "Project": "sample", "Service": "api", "State": "running", "Health": ""}],
            inspect=(image, "running", False, None, "sample", "api"))
        result = self.execute(raw_manifest=raw, expected_identity=identity,
            expected_image_namespace=namespace, resolve_pushed_image=resolver, target=target, executor=executor)
        self.assertEqual((result.image, result.source_repository, result.source_sha, result.run_id,
                          result.attempt, result.services, result.migrated),
            (image, "other/service", "f"*40, 76543, 7, ("api",), False))
        self.assertFalse(any("exec" in call[0] for call in executor.calls))
        self.assert_retained_configuration(executor)

    def test_runtime_contents_are_never_opened_and_inspect_is_narrow(self):
        original = os.open
        builtin_open, io_open = builtins.open, io.open
        runtime = Path(self.target.runtime_env_path)
        def guarded(path, *args, **kwargs):
            self.assertNotEqual(Path(path), runtime, "runtime input must remain metadata-only")
            return original(path, *args, **kwargs)
        def guard_reader(function):
            def read(path, *args, **kwargs):
                if not isinstance(path, int): self.assertNotEqual(Path(path), runtime)
                return function(path, *args, **kwargs)
            return read
        executor = FakeExecutor()
        with patch.object(pt.os, "open", side_effect=guarded), \
             patch.object(builtins, "open", side_effect=guard_reader(builtin_open)), \
             patch.object(io, "open", side_effect=guard_reader(io_open)):
            self.execute(executor=executor)
        templates = [call[0][call[0].index("--format")+1] for call in executor.calls if "inspect" in call[0] and "image" not in call[0]]
        self.assertEqual(len(templates), 3)
        self.assertTrue(all("Config.Env" not in t and "if .State.Health" in t for t in templates))
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            self.execute(executor=FakeExecutor())
            with self.assertRaises(pt.PrebuiltTargetError) as caught:
                self.execute(executor=FakeExecutor(fail_at=lambda a: "ps" in a))
        self.assertEqual((output.getvalue(), errors.getvalue()), ("", ""))
        self.assertEqual(str(caught.exception), "command_failed")

    def test_invalid_clock_and_deadline_values_do_not_reach_registry_or_commands(self):
        for value in (True, float("nan"), float("inf"), 10**400):
            executor = FakeExecutor()
            with self.assertRaises(pt.PrebuiltTargetError):
                self.execute(clock=lambda: value, executor=executor)
            with self.assertRaises(pt.PrebuiltTargetError):
                self.execute(clock=lambda: 100.0, deadline=value, executor=executor)
            self.assertEqual(executor.calls, [])
        self.assertEqual(self.resolver_calls, [])

    def test_ps_project_duplicate_id_and_unhealthy_state_reject_after_up(self):
        base = [
            {"ID": "a"*64, "Project": "sample", "Service": "web", "State": "running", "Health": "healthy"},
            {"ID": "c"*64, "Project": "sample", "Service": "worker", "State": "running", "Health": ""},
            {"ID": "d"*64, "Project": "sample", "Service": "db", "State": "running", "Health": "healthy"},
        ]
        for changes in ({"Project": "other"}, {"Project": None}, {"ID": "c"*64},
                        {"Health": "unhealthy"}, {"ExitCode": True}, {"Service": []}):
            executor = FakeExecutor(ps=[dict(base[0], **changes), *base[1:]])
            with self.assertRaises(pt.PrebuiltTargetError): self.execute(executor=executor)
            self.assertTrue(any("up" in call[0] for call in executor.calls))
            self.assertFalse(any("inspect" in call[0] and "image" not in call[0] for call in executor.calls))
            self.assert_retained_configuration(executor)

    @unittest.skipIf(os.name == "nt", "target POSIX link semantics")
    def test_control_symlink_hardlink_and_writable_parent_reject_before_registry(self):
        control = self.app/"compose.yaml"
        saved = self.app/"saved.yaml"
        control.rename(saved); control.symlink_to(saved)
        executor = FakeExecutor()
        with self.assertRaises(pt.PrebuiltTargetError): self.execute(executor=executor)
        self.assertEqual(executor.calls, [])
        control.unlink(); os.link(saved, control)
        with self.assertRaises(pt.PrebuiltTargetError): self.execute(executor=executor)
        self.assertEqual(executor.calls, [])
        control.unlink(); saved.rename(control)
        self.app.chmod(0o777)
        with self.assertRaises(pt.PrebuiltTargetError): self.execute(executor=executor)
        self.assertEqual(executor.calls, [])
        self.app.chmod(0o700)
        self.assertEqual(self.resolver_calls, [])

    def test_runtime_control_alias_rejects_before_open_or_callback(self):
        control = self.app/"compose.yaml"
        if os.name != "nt": control.chmod(0o600)
        executor = FakeExecutor()
        with patch.object(pt, "_read_control", side_effect=AssertionError("must not open runtime alias")):
            with self.assertRaisesRegex(pt.PrebuiltTargetError, "runtime_scope_invalid"):
                self.execute(target=replace(self.target, runtime_env_path=str(control)), executor=executor)
        self.assertEqual((self.resolver_calls, executor.calls), ([], []))

    def test_private_runtime_config_and_temporary_paths_stay_outside_application_tree(self):
        cases = [replace(self.target, runtime_env_path=str(self.app/"private-runtime.txt")),
                 replace(self.target, docker_config_dir=str(self.app/"private-docker")),
                 replace(self.target, temporary_parent=str(self.app/"private-tmp"))]
        for target in cases:
            executor = FakeExecutor()
            with patch.object(pt, "_private_inputs", side_effect=AssertionError("reject before filesystem")):
                with self.assertRaisesRegex(pt.PrebuiltTargetError, "runtime_scope_invalid"):
                    self.execute(target=target, executor=executor)
            self.assertEqual(executor.calls, [])
        self.assertEqual(self.resolver_calls, [])

    def test_complete_legacy_compose_ps_array_is_supported(self):
        rows = [{"ID": "a"*64, "Project": "sample", "Service": "web", "State": "running", "Health": "healthy"},
                {"ID": "c"*64, "Project": "sample", "Service": "worker", "State": "running", "Health": ""},
                {"ID": "d"*64, "Project": "sample", "Service": "db", "State": "running", "Health": "healthy"}]
        executor = FakeExecutor(ps=json.dumps(rows).encode())
        result = self.execute(executor=executor)
        self.assertEqual((result.image,result.services), (IMAGE,("db","web","worker")))
        self.assertEqual(sum("inspect" in call[0] and "image" not in call[0] for call in executor.calls), 3)
        self.assert_retained_configuration(executor)

    def test_compose_ps_fields_beyond_the_ones_read_are_ignored_but_the_read_ones_stay_strict(self):
        # Pilot step 8: Compose 5.7.0 prints twelve more fields per row than the nine this decoder used to allow, and every
        # real deployment failed with compose_ps_invalid right after migrate. Unknown keys are ignored, never interpreted.
        extras = {"Name": "x-1", "Command": "run", "Publishers": [], "CreatedAt": "2026-11-14", "Engine": "docker",
                  "Image": "i", "Labels": "a=b,c=d", "LocalVolumes": "0", "Mounts": "", "Names": "x-1", "Networks": "n",
                  "Ports": "", "RunningFor": "1s", "Size": "0B", "Status": "Up 1 second", "Future": {"nested": [1, None]}}
        base = [
            {"ID": "a"*64, "Project": "sample", "Service": "web", "State": "running", "Health": "healthy", **extras},
            {"ID": "c"*64, "Project": "sample", "Service": "worker", "State": "running", "Health": "", **extras},
            {"ID": "d"*64, "Project": "sample", "Service": "db", "State": "running", "Health": "healthy", **extras},
        ]
        executor = FakeExecutor(ps=base)
        result = self.execute(executor=executor)
        self.assertEqual((result.image, result.services), (IMAGE, ("db", "web", "worker")))
        self.assertEqual(sum("inspect" in call[0] and "image" not in call[0] for call in executor.calls), 3)
        self.assert_retained_configuration(executor)
        for changes in ({"Project": "other"}, {"Project": None}, {"ID": "c"*64}, {"Health": "unhealthy"},
                        {"ExitCode": True}, {"ExitCode": 1}, {"Service": []}, {"State": "exited"}):
            executor = FakeExecutor(ps=[dict(base[0], **changes), *base[1:]])
            with self.assertRaises(pt.PrebuiltTargetError):
                self.execute(executor=executor)
            self.assertFalse(any("inspect" in call[0] and "image" not in call[0] for call in executor.calls))
        # A duplicated key of any name is still refused by the strict JSON reader.
        duplicate = (b'{"ID":"' + b"a"*64 + b'","ID":"' + b"a"*64 + b'","Project":"sample","Service":"web","State":"running"}\n')
        with self.assertRaises(pt.PrebuiltTargetError):
            pt._decode_ps(duplicate, {"web"}, "sample")

    def test_docker_engines_extra_trailing_newline_after_the_inspect_template_is_accepted_exactly_once(self):
        # Pilot step 8: Docker Engine 29.9.3 prints the template's own final newline plus one of its own, so the real
        # output ends in "\n\n" and splitlines() gave 9 items; every real deployment failed container_inspect_invalid.
        executor = FakeExecutor()
        executor.inspect_suffix = b"\n"
        result = self.execute(executor=executor)
        self.assertEqual((result.image, result.services), (IMAGE, ("db", "web", "worker")))
        self.assertEqual(sum("inspect" in call[0] and "image" not in call[0] for call in executor.calls), 3)
        self.assert_retained_configuration(executor)
        for suffix in (b"\n\n", b"\n\n\n"):
            executor = FakeExecutor()
            executor.inspect_suffix = suffix
            with self.assertRaisesRegex(pt.PrebuiltTargetError, "container_inspect_invalid"):
                self.execute(executor=executor)
        # The tolerance never turns a wrong field count into a pass, with or without Docker's extra newline.
        for extra, suffix in ((("seventh",), b"\n"), (("seventh",), b""), (("a", "b", "c"), b"\n")):
            executor = FakeExecutor(inspect=lambda service, extra=extra: (
                IMAGE if service != "db" else SIDECAR, "running", False, None, "sample", service, "/x", "/y", *extra))
            executor.inspect_suffix = suffix
            with self.assertRaisesRegex(pt.PrebuiltTargetError, "container_inspect_invalid"):
                self.execute(executor=executor)

    def test_configured_health_requires_observed_healthy_state(self):
        for health, disabled, succeeds in ((None, False, False), ("healthy", False, True), (None, True, True)):
            executor = FakeExecutor()
            executor.config["services"]["web"]["healthcheck"] = {"test": ["CMD", "true"], "disable": disabled}
            executor.inspect = lambda service: (IMAGE if service != "db" else SIDECAR,
                "running", False, health if service == "web" else None, "sample", service)
            if succeeds:
                self.assertEqual(self.execute(executor=executor).image, IMAGE)
            else:
                with self.assertRaisesRegex(pt.PrebuiltTargetError, "container_unhealthy"):
                    self.execute(executor=executor)
            self.assertTrue(any("inspect" in call[0] and "image" not in call[0] for call in executor.calls))
            self.assert_retained_configuration(executor)

    def test_override_is_real_private_yaml_with_build_reset_then_removed(self):
        observed = []

        def inspect_command(argv):
            if "config" in argv and "--env-file" in argv:
                override = Path(argv[argv.index("--file", argv.index("--file") + 1) + 1])
                observed.append((override, override.stat().st_mode & 0o777, override.read_text(encoding="utf-8")))
        self.execute(executor=FakeExecutor(hook=inspect_command))
        path, mode, payload = observed[0]
        if os.name != "nt":
            self.assertEqual(mode, 0o600)
        self.assertEqual(payload, 'services:\n' + ''.join(
            f'  {s}:\n    image: "{IMAGE}"\n    build: !reset null\n'
            f'    env_file: [{json.dumps(self.target.runtime_env_path)}]\n' for s in ('web', 'worker')))
        self.assertFalse(path.exists())

    def test_redeploy_keeps_each_generation_until_the_new_labels_are_confirmed(self):
        first = FakeExecutor()
        first.config["services"]["web"]["environment"] = {"SETTING": "first"}
        self.execute(executor=first)
        previous = self.assert_retained_configuration(first)

        def while_deploying(argv):
            if "up" in argv or ("inspect" in argv and "image" not in argv):
                self.assert_retained_configuration(first)
                self.assertNotEqual(second.activated, previous)
                self.assert_retained_configuration(second)

        second = FakeExecutor(hook=while_deploying, fail_at=lambda argv: "up" in argv)
        second.config["services"]["web"]["environment"] = {"SETTING": "second"}
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "command_failed"):
            self.execute(executor=second)
        partial = self.assert_retained_configuration(second)
        self.assert_retained_configuration(first)

        interrupted = self.tmp / "prebuilt-target-config-sample-abandon0"
        interrupted.mkdir(mode=0o700)
        for filename in ("override.yaml", "compose.json"):
            payload = interrupted / filename
            payload.write_text("synthetic", encoding="utf-8")
            payload.chmod(0o600)
        def while_confirming(argv):
            if "inspect" in argv:
                self.assert_retained_configuration(first)
                self.assert_retained_configuration(second)

        final = FakeExecutor(hook=while_confirming)
        final.config["services"]["web"]["environment"] = {"SETTING": "third"}
        self.execute(executor=final)
        current = self.assert_retained_configuration(final)
        self.assertNotEqual(current, previous)
        self.assertFalse(previous.exists())
        self.assertFalse(partial.exists())
        self.assertFalse(interrupted.exists())
        self.assertEqual(list(self.tmp.iterdir()), [current.parent])

    def test_retains_previous_configuration_if_container_reports_its_old_label(self):
        first = FakeExecutor()
        self.execute(executor=first)
        previous = self.assert_retained_configuration(first)

        def mixed_generation(service):
            return (SIDECAR if service == "db" else IMAGE, "running", False, "healthy", "sample", service,
                    str(self.app), str(previous))

        second = FakeExecutor(inspect=mixed_generation)
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "container_configuration_mismatch"):
            self.execute(executor=second)
        self.assert_retained_configuration(first)
        self.assert_retained_configuration(second)

    def test_rejects_wrong_working_directory_even_with_the_current_config_label(self):
        def wrong_directory(service):
            return (SIDECAR if service == "db" else IMAGE, "running", False, "healthy", "sample", service,
                    str(self.tmp), str(executor.activated))

        executor = FakeExecutor(inspect=wrong_directory)
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "container_configuration_mismatch"):
            self.execute(executor=executor)
        self.assert_retained_configuration(executor)

    def test_retains_older_configuration_when_compose_omits_a_project_container(self):
        first = FakeExecutor()
        self.execute(executor=first)
        second = FakeExecutor(extra_project_ids=("f" * 64,))
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "container_inventory_mismatch"):
            self.execute(executor=second)
        self.assert_retained_configuration(first)
        self.assert_retained_configuration(second)

    @unittest.skipIf(os.name == "nt", "target uses POSIX flock")
    def test_concurrent_activation_on_same_target_is_refused(self):
        def concurrently_deploy(argv):
            if "up" in argv:
                parallel = FakeExecutor()
                with self.assertRaisesRegex(pt.PrebuiltTargetError, "configuration_lock_unavailable"):
                    self.execute(executor=parallel)
                self.assertEqual(parallel.calls, [])

        self.execute(executor=FakeExecutor(hook=concurrently_deploy))

    def test_render_must_reload_without_the_provider_input(self):
        class NonReusable(FakeExecutor):
            def run(self, argv, **kwargs):
                result = super().run(argv, **kwargs)
                if "config" in argv and "--env-file" not in argv:
                    return pt._CommandResult(0, b'{"services":{}}')
                return result

        executor = NonReusable()
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "compose_configuration_not_reusable"):
            self.execute(executor=executor)
        self.assertFalse(any("pull" in call[0] for call in executor.calls))
        self.assert_private_temp_empty()

        executor = FakeExecutor()
        executor.config["services"]["web"]["env_file"] = [self.target.runtime_env_path]
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "compose_configuration_not_reusable"):
            self.execute(executor=executor)
        self.assertEqual(len(executor.calls), 1)
        self.assert_private_temp_empty()

    def test_initial_temp_identity_failure_cleans_empty_owned_directory(self):
        identity = pt._identity
        def broken(path, **kwargs):
            if Path(path).parent == self.tmp:
                raise pt.PrebuiltTargetError("synthetic_identity_failure")
            return identity(path, **kwargs)
        executor = FakeExecutor()
        with patch.object(pt, "_identity", side_effect=broken):
            with self.assertRaisesRegex(pt.PrebuiltTargetError, "synthetic_identity_failure"):
                self.execute(executor=executor)
        self.assertEqual(executor.calls, [])
        self.assertEqual(self.resolver_calls, [(NAMESPACE,TAG)])
        self.assert_private_temp_empty()

    def test_default_executor_is_selected_with_fixed_local_endpoint(self):
        executor = FakeExecutor()
        with patch.object(pt, "_SubprocessExecutor", return_value=executor) as factory:
            result = self.execute()
        factory.assert_called_once_with()
        self.assertEqual(result.image, IMAGE)
        self.assertTrue(executor.calls)
        self.assertTrue(all(c[0][:3] == ("docker", "--host", "unix:///var/run/docker.sock") for c in executor.calls))
        self.assertTrue(all("DOCKER_HOST" not in c[2] and "DOCKER_CONTEXT" not in c[2] for c in executor.calls))
        self.assert_retained_configuration(executor)

    def test_docker_profile_rejects_helpers_plugins_contexts_and_unscoped_credentials(self):
        profile = self.docker/"config.json"
        for value in ({}, {"auths":{}}, {"auths":{"other.example":{}}},
                      {"auths":{"ghcr.io":{}}, "credsStore":"synthetic-helper"},
                      {"auths":{"ghcr.io":{}}, "credHelpers":{"ghcr.io":"synthetic-helper"}},
                      {"auths":{"ghcr.io":{}}, "currentContext":"synthetic-remote"},
                      {"auths":{"ghcr.io":{}}, "cliPluginsExtraDirs":["/tmp/plugins"]},
                      {"auths":{"ghcr.io":{"auth":"not-base64"}}}):
            profile.write_text(json.dumps(value),encoding="utf-8")
            executor = FakeExecutor()
            with self.assertRaisesRegex(pt.PrebuiltTargetError,"docker_profile_invalid"):
                self.execute(executor=executor)
            self.assertEqual(executor.calls,[])
        profile.write_text('{"auths":{"ghcr.io":{}}}',encoding="utf-8")
        (self.docker/"cli-plugins").mkdir()
        with self.assertRaisesRegex(pt.PrebuiltTargetError,"docker_profile_invalid"):
            self.execute(executor=FakeExecutor())
        self.assertEqual(self.resolver_calls,[])

    def test_compose_external_references_and_unsafe_yaml_reject_before_credentials(self):
        cases = ["include: child.yaml\nservices: {}\n", "include:\n  - path: child.yaml\nservices: {}\n",
                 "services:\n  web:\n    extends: {file: child.yaml, service: base}\n",
                 "services:\n  web:\n    env_file: child.txt\n", "services:\n  web:\n    label_file: child.txt\n",
                 "configs:\n  app: {file: child.txt}\nservices: {}\n", "secrets:\n  key: {file: child.txt}\nservices: {}\n",
                 "services: {}\nservices: {}\n", "services: &base {}\nx: *base\n", "services: !!python/object:fixture {}\n"]
        control = self.app/"compose.yaml"
        for content in cases:
            control.write_text(content,encoding="utf-8")
            target = replace(self.target,compose=(pt.ComposeControl("compose.yaml",hashlib.sha256(content.encode()).hexdigest()),))
            executor=FakeExecutor()
            with patch.object(pt,"_docker_profile",side_effect=AssertionError("no credentials before control validation")):
                with self.assertRaises(pt.PrebuiltTargetError):self.execute(target=target,executor=executor)
            self.assertEqual(executor.calls,[])
        self.assertEqual(self.resolver_calls,[])

    def test_pinned_yaml_parser_and_bounded_node_subset_have_positive_control(self):
        import yaml
        path = SCRIPT_DIR.parents[1]/"toolchains/compose-parser-requirements.txt"
        contract = json.loads((path.parent/"deploy-python.json").read_text(encoding="utf-8"))
        pin = next(item for item in contract["distributions"] if item["name"] == "PyYAML")
        requirements = [line for line in path.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
        self.assertEqual(pin["version"], pt.COMPOSE_PARSER_VERSION)
        self.assertEqual(requirements, [f"PyYAML=={pt.COMPOSE_PARSER_VERSION} --hash=sha256:{pin['sha256']}"])
        self.assertEqual(yaml.__version__,"6.0.5")
        pt._validate_compose_control(b'services:\n  web:\n    environment:\n      NOTE: "include: data, not a directive"\n    volumes: ["app-data:/data"]\nvolumes:\n  app-data: {}\n')
        with patch.object(yaml,"__version__","0.0.0"):
            with self.assertRaisesRegex(pt.PrebuiltTargetError,"compose_parser_unavailable"):
                self.execute(executor=FakeExecutor())
        for content in (b"services: "+b"["*65+b"]"*65, b"services: {}\nx: ["+b"1,"*4096+b"]"):
            with self.assertRaises(pt.PrebuiltTargetError):pt._validate_compose_control(content)

    def test_scoped_synthetic_docker_auth_is_never_logged_or_returned(self):
        import base64
        sentinel = "synthetic-private-registry-token"
        value = base64.b64encode(("fixture-user:"+sentinel).encode()).decode()
        (self.docker/"config.json").write_text(json.dumps({"auths":{"ghcr.io":{"auth":value}}}),encoding="utf-8")
        output,errors = io.StringIO(),io.StringIO()
        executor = FakeExecutor()
        with contextlib.redirect_stdout(output),contextlib.redirect_stderr(errors):
            result = self.execute(executor=executor)
        self.assertEqual((output.getvalue(),errors.getvalue()),("",""))
        self.assertNotIn(sentinel,repr(result)); self.assertNotIn(value,repr(result))
        with patch.object(pt,"_docker_profile",side_effect=AssertionError("runtime alias must reject before read")):
            with self.assertRaisesRegex(pt.PrebuiltTargetError,"runtime_scope_invalid"):
                self.execute(target=replace(self.target,runtime_env_path=str(self.docker/"config.json")),executor=FakeExecutor())
        self.assert_retained_configuration(executor)

    def test_static_or_parsed_manifest_rejected_before_target_command(self):
        bundle = b"static target fixture"
        static = rm.produce_static_manifest(IDENTITY, artifact_id=998877, bundle=bundle, bundle_length=len(bundle))
        executor = FakeExecutor()
        with self.assertRaises(pt.PrebuiltTargetError):
            self.execute(raw_manifest=static, executor=executor)
        with self.assertRaises(pt.PrebuiltTargetError):
            self.execute(raw_manifest=json.loads(self.raw), executor=executor)
        self.assertEqual(executor.calls, [])
        self.assertEqual(self.resolver_calls, [])
        self.assert_private_temp_empty()

    def test_untrusted_target_shapes_reject_before_registry_callback(self):
        cases = [
            replace(self.target, project_name="sample;touch"),
            replace(self.target, environment="production"),
            replace(self.target, application_dir=str(self.app / ".." / "application")),
            replace(self.target, compose=(pt.ComposeControl("../compose.yaml", self.control_hash),)),
            replace(self.target, image_services=("web", "web")),
            replace(self.target, sidecar_images=(("web", SIDECAR),)),
            replace(self.target, sidecar_images=(("db", "postgres:latest"),)),
            replace(self.target, migrate_service="db"),
        ]
        for target in cases:
            with self.subTest(target=target):
                executor = FakeExecutor()
                with self.assertRaises(pt.PrebuiltTargetError):
                    self.execute(target=target, executor=executor)
                self.assertEqual(executor.calls, [])
        self.assertEqual(self.resolver_calls, [])
        self.assert_private_temp_empty()

    def test_invalid_identity_and_namespace_scalars_reject_before_profile_access(self):
        for identity, namespace in ((replace(IDENTITY, repository="bad\nrepo"),NAMESPACE),
                                    (replace(IDENTITY,sha="invalid"),NAMESPACE),
                                    (replace(IDENTITY,run_id=True),NAMESPACE),
                                    (replace(IDENTITY,run_id=10**100),NAMESPACE),
                                    (replace(IDENTITY,attempt=2**31),NAMESPACE),
                                    (replace(IDENTITY,repository="owner/"+"a"*256),NAMESPACE),
                                    (IDENTITY,"ghcr.io/bad\nrepo"), (IDENTITY,"other.example/app")):
            executor = FakeExecutor()
            with patch.object(pt,"_private_inputs",side_effect=AssertionError("must validate before credential access")):
                with self.assertRaises(pt.PrebuiltTargetError):
                    self.execute(expected_identity=identity,expected_image_namespace=namespace,executor=executor)
            self.assertEqual(executor.calls,[])
        self.assertEqual(self.resolver_calls,[])

    def test_malformed_or_cross_source_manifest_rejects_before_credential_profile(self):
        wrong=json.loads(self.raw);wrong["source_sha"]="f"*40
        static=rm.produce_static_manifest(IDENTITY,artifact_id=998877,bundle=b"fixture",bundle_length=7)
        for raw in (b"{}", b"not JSON", rm._encode_manifest(wrong),static):
            executor=FakeExecutor()
            with patch.object(pt,"_private_inputs",side_effect=AssertionError("no private credential access")):
                with self.assertRaises(pt.PrebuiltTargetError):self.execute(raw_manifest=raw,executor=executor)
            self.assertEqual(executor.calls,[])
        self.assertEqual(self.resolver_calls,[])

    def test_control_hash_and_private_runtime_permissions_reject_before_registry(self):
        executor = FakeExecutor()
        with self.assertRaises(pt.PrebuiltTargetError):
            self.execute(target=replace(self.target, compose=(pt.ComposeControl("compose.yaml", "f" * 64),)),
                         executor=executor)
        self.assertEqual(executor.calls, [])
        if os.name != "nt":
            (self.job / "runtime-input.txt").chmod(0o644)
            with self.assertRaises(pt.PrebuiltTargetError):
                self.execute(executor=executor)
            self.assertEqual(executor.calls, [])
        self.assertEqual(self.resolver_calls, [])
        self.assert_private_temp_empty()

    def test_noncanonical_sidecar_images_reject_before_registry_or_command(self):
        for name in ("ghcr.io/library/postgres/", "ghcr.io/library//postgres", "ghcr.io/library/postgres.",
                     "ghcr.io/library/../postgres", "ghcr..io/library/postgres", "-bad.io/library/postgres",
                     "ghcr.io:0/library/postgres", "ghcr.io:65536/library/postgres", "ghcr.io/"+"a"*256):
            executor = FakeExecutor()
            with self.assertRaisesRegex(pt.PrebuiltTargetError, "sidecar_image_invalid"):
                self.execute(target=replace(self.target, sidecar_images=(("db", name+"@sha256:"+"b"*64),)), executor=executor)
            self.assertEqual(executor.calls, [])
        self.assertEqual(self.resolver_calls, [])

    def test_wrong_identity_namespace_digest_and_static_never_execute(self):
        executor = FakeExecutor()
        for identity, namespace, resolver in (
            (replace(IDENTITY, sha="f" * 40), NAMESPACE, self.resolver),
            (IDENTITY, "ghcr.io/other/app-backend", self.resolver),
        ):
            with self.subTest(identity=identity, namespace=namespace):
                with self.assertRaises(pt.PrebuiltTargetError):
                    self.execute(expected_identity=identity, expected_image_namespace=namespace,
                                 resolve_pushed_image=resolver, executor=executor)
                self.assertEqual(self.resolver_calls, [])
        self.assertEqual(executor.calls, [])
        self.assert_private_temp_empty()

    def test_digest_mismatch_requires_registry_read_but_no_target_command(self):
        calls = []
        def resolver(namespace, tag):
            calls.append((namespace, tag))
            return {"repository": namespace, "tag": tag, "digest": "sha256:"+"c"*64}
        executor = FakeExecutor()
        with self.assertRaises(pt.PrebuiltTargetError):
            self.execute(resolve_pushed_image=resolver, executor=executor)
        self.assertEqual(calls, [(NAMESPACE,TAG)])
        self.assertEqual(executor.calls, [])
        self.assert_private_temp_empty()

    def test_rendered_build_unknown_service_and_wrong_image_reject_before_pull(self):
        cases = [
            {"services": {"web": {"image": IMAGE, "build": {"context": "."}},
                           "worker": {"image": IMAGE}, "db": {"image": SIDECAR}}},
            {"services": {"web": {"image": IMAGE}, "worker": {"image": IMAGE},
                           "db": {"image": SIDECAR}, "rogue": {"image": SIDECAR}}},
            {"services": {"web": {"image": NAMESPACE + ":latest"}, "worker": {"image": IMAGE},
                           "db": {"image": SIDECAR}}},
        ]
        for config in cases:
            executor = FakeExecutor(config=config)
            with self.assertRaises(pt.PrebuiltTargetError):
                self.execute(executor=executor)
            self.assertFalse(any("pull" in call[0] for call in executor.calls))
            self.assert_private_temp_empty()

    def test_ps_requires_complete_unique_running_service_set(self):
        base = [
            {"ID": "a" * 64, "Name": "sample-web-1", "Project": "sample", "Service": "web", "State": "running", "Health": "healthy"},
            {"ID": "c" * 64, "Name": "sample-worker-1", "Project": "sample", "Service": "worker", "State": "running", "Health": ""},
            {"ID": "d" * 64, "Name": "sample-db-1", "Project": "sample", "Service": "db", "State": "running", "Health": "healthy"},
        ]
        cases = [
            [], base[:-1], base + [base[0]],
            [dict(row, ID="not-a-container") if row["Service"] == "db" else row for row in base],
            [dict(row, State="exited") if row["Service"] == "worker" else row for row in base],
            [dict(row, State="restarting") if row["Service"] == "web" else row for row in base],
            b'{"ID":"' + b"a" * 64 + b'","Service":"web","State":"running","Health":"healthy"}\n{"ID":"' + b"c" * 64 + b'","Service":"worker","State":"running","Health":""}\n',
        ]
        for rows in cases:
            executor = FakeExecutor(ps=rows)
            with self.subTest(rows=type(rows).__name__, count=len(rows) if hasattr(rows, "__len__") else -1):
                with self.assertRaises(pt.PrebuiltTargetError):
                    self.execute(executor=executor)
            self.assert_retained_configuration(executor)

    def test_observed_container_image_project_service_and_health_are_authoritative(self):
        mutations = {
            "wrong-image": lambda s: ("ghcr.io/elsewhere/app@sha256:" + "c" * 64, "running", False, "healthy", "sample", s),
            "wrong-project": lambda s: (IMAGE if s != "db" else SIDECAR, "running", False, "healthy", "other", s),
            "wrong-service": lambda s: (IMAGE if s != "db" else SIDECAR, "running", False, "healthy", "sample", "rogue"),
            "restarting": lambda s: (IMAGE if s != "db" else SIDECAR, "running", True, "healthy", "sample", s),
            "unhealthy": lambda s: (IMAGE if s != "db" else SIDECAR, "running", False, "unhealthy", "sample", s),
            "not-running": lambda s: (IMAGE if s != "db" else SIDECAR, "exited", False, None, "sample", s),
        }
        for label, inspect in mutations.items():
            with self.subTest(label=label):
                executor = FakeExecutor(inspect=inspect)
                with self.assertRaises(pt.PrebuiltTargetError):
                    self.execute(executor=executor)
                self.assert_retained_configuration(executor)

    def test_failure_at_each_command_retains_only_potentially_activated_configurations(self):
        predicates = [
            # Failures before the first up come first: later ones keep their configuration in the shared folder.
            lambda a: "config" in a, lambda a: "pull" in a, lambda a: "image" in a,
            lambda a: "up" in a, lambda a: "exec" in a,
            lambda a: "ps" in a, lambda a: "inspect" in a and "image" not in a,
        ]
        for predicate in predicates:
            executor = FakeExecutor(fail_at=predicate)
            with self.assertRaises(pt.PrebuiltTargetError) as caught:
                self.execute(executor=executor)
            self.assertEqual(caught.exception.__cause__, None)
            self.assertNotIn("synthetic-secret", str(caught.exception))
            if executor.activated is None:
                self.assert_private_temp_empty()
            else:
                self.assert_retained_configuration(executor)

    def test_deadline_blocks_commands_and_no_result_is_returned(self):
        now = [10.0]

        def clock():
            return now[0]

        class Slow(FakeExecutor):
            def run(inner, *args, **kwargs):
                now[0] = 20.0
                return super().run(*args, **kwargs)

        executor = Slow()
        with self.assertRaises(pt.PrebuiltTargetError):
            self.execute(executor=executor, clock=clock, deadline=15.0)
        self.assertEqual(len(executor.calls), 1)
        self.assert_private_temp_empty()

    def test_registry_callback_checks_budget_after_parsing_and_after_read(self):
        now = [100.0]
        parse = rm._parse_manifest
        executor = FakeExecutor()
        def late_parse(raw):
            value = parse(raw)
            now[0] = 102.0
            return value
        with patch.object(rm, "_parse_manifest", side_effect=late_parse):
            with self.assertRaises(pt.PrebuiltTargetError):
                self.execute(executor=executor, clock=lambda: now[0], deadline=101)
        self.assertEqual((self.resolver_calls, executor.calls), ([], []))
        now[0] = 100.0
        calls = []
        def late_resolve(namespace, tag):
            calls.append((namespace, tag))
            now[0] = 102.0
            return registry_read(namespace, tag)
        with self.assertRaises(pt.PrebuiltTargetError):
            self.execute(executor=executor, clock=lambda: now[0], deadline=101, resolve_pushed_image=late_resolve)
        self.assertEqual(calls, [(NAMESPACE, TAG)])
        self.assertEqual(executor.calls, [])
        self.assert_private_temp_empty()

    def test_file_replacement_between_commands_fails_closed(self):
        replaced = [False]

        def hook(argv):
            if "config" in argv and not replaced[0]:
                replaced[0] = True
                control = self.app / "compose.yaml"
                control.unlink()
                control.write_text("services: {bad: true}\n", encoding="utf-8")

        executor = FakeExecutor(hook=hook)
        with self.assertRaises(pt.PrebuiltTargetError):
            self.execute(executor=executor)
        self.assertEqual(len(executor.calls), 1)
        self.assert_private_temp_empty()

    def test_ps_rejects_duplicate_keys_mixed_oversized_and_unsafe_metadata(self):
        cases = [
            b'{"ID":"' + b"a" * 64 + b'","ID":"' + b"a" * 64 + b'","Service":"web","State":"running","Health":"healthy"}\n',
            b'{"services":[]}\n[]\n',
            b"x" * (pt.MAX_METADATA_BYTES + 1),
            b'{"ID":"' + b"a" * 64 + b'","Service":"web","State":"running","Health":"healthy","Command":"secret"}\n',
        ]
        for raw in cases:
            executor = FakeExecutor(ps=raw)
            with self.assertRaises(pt.PrebuiltTargetError):
                self.execute(executor=executor)
            self.assert_retained_configuration(executor)


class StartupGateTests(TargetFixture):
    """WM-INF-117: every automatically restarting service of a prebuilt target runs behind the recovery startup gate."""

    RESTARTING = {
        "services": {
            "web": {"image": IMAGE, "restart": "unless-stopped", "environment": {"A": "1"},
                    "volumes": [{"type": "volume", "source": "media", "target": "/media", "volume": {}}]},
            "worker": {"image": IMAGE, "restart": "no"},
            "db": {"image": SIDECAR, "restart": "unless-stopped"},
        },
    }

    def deployed(self, executor):
        return json.loads(executor.activated.read_bytes())

    def test_a_restarting_service_gets_the_gate_entrypoint_the_read_only_mount_and_keeps_its_original_command(self):
        executor = FakeExecutor(config=json.loads(json.dumps(self.RESTARTING)))
        executor.image_commands[IMAGE] = (["docker-entrypoint.sh"], ["serve", "--port=8000", "--home=$HOME"])
        self.execute(executor=executor)
        web = self.deployed(executor)["services"]["web"]
        self.assertEqual(web["entrypoint"][:2], ["/bin/sh", "-c"])
        self.assertEqual(web["entrypoint"][3], "webapp-recovery-gate-v1")
        self.assertEqual(web["command"], [])
        script = web["entrypoint"][2]
        self.assertIn("IFS= read -r gate_state < /run/webapp-recovery/gate || gate_state=blocked", script)
        self.assertIn('[ "$$gate_state" = open ] && break', script)
        self.assertTrue(script.endswith("exec docker-entrypoint.sh serve --port=8000 '--home=$$HOME'"))
        self.assertEqual(web["volumes"][0], {"type": "volume", "source": "media", "target": "/media", "volume": {}})
        self.assertEqual(web["volumes"][1], {
            "type": "bind", "source": str(self.gate_root / "gates" / "sample"), "target": "/run/webapp-recovery",
            "read_only": True, "bind": {"create_host_path": False}})
        self.assertEqual(web["environment"], {"A": "1"})
        self.assertEqual(web["restart"], "unless-stopped")

    def test_services_without_a_restart_policy_and_the_database_stay_as_rendered(self):
        executor = FakeExecutor(config=json.loads(json.dumps(self.RESTARTING)))
        self.execute(executor=executor)
        deployed = self.deployed(executor)["services"]
        self.assertEqual(deployed["worker"], self.RESTARTING["services"]["worker"])
        self.assertEqual(deployed["db"], self.RESTARTING["services"]["db"])
        self.assertEqual(executor.image_inspected, [IMAGE])  # command inspection stays gate-specific
        self.assertCountEqual(executor.label_inspected, [IMAGE, SIDECAR])

    def test_an_entrypoint_override_in_the_configuration_clears_the_image_command_and_is_kept(self):
        config = {"services": {"web": {"image": IMAGE, "restart": "always", "entrypoint": ["/app/run"]},
                               "worker": {"image": IMAGE, "restart": "always", "command": ["work", "--n=2"]},
                               "db": {"image": SIDECAR}}}
        executor = FakeExecutor(config=config)
        executor.image_commands[IMAGE] = (["image-entry"], ["image-cmd"])
        self.execute(executor=executor)
        deployed = self.deployed(executor)["services"]
        self.assertTrue(deployed["web"]["entrypoint"][2].endswith("exec /app/run"))
        self.assertTrue(deployed["worker"]["entrypoint"][2].endswith("exec image-entry work --n=2"))

    def test_compose_rendered_dollar_escapes_are_undone_so_the_service_gets_the_argv_docker_would_run(self):
        # `compose config` writes a literal `$` as `$$`; the gate doubles once, so the installed command still has one `$$`
        # in the model (= one literal `$` for Docker), never `$$$$`.
        config = {"services": {"web": {"image": IMAGE, "restart": "always", "entrypoint": ["sh", "-c", "echo $$HOME"]},
                               "worker": {"image": IMAGE}, "db": {"image": SIDECAR}}}
        executor = FakeExecutor(config=config)
        self.execute(executor=executor)
        script = self.deployed(executor)["services"]["web"]["entrypoint"][2]
        self.assertTrue(script.endswith("exec sh -c 'echo $$HOME'"))
        self.assertNotIn("$$$$", script)

    def test_docker_engines_extra_trailing_newline_after_the_image_command_template_is_accepted_exactly_once(self):
        # Measured on the staging host: `docker image inspect --format` of a two-line template ends in "\n\n".
        executor = FakeExecutor(config=json.loads(json.dumps(self.RESTARTING)))
        executor.image_suffix = b"\n"
        self.execute(executor=executor)
        self.assertEqual(self.deployed(executor)["services"]["web"]["entrypoint"][3], "webapp-recovery-gate-v1")
        for suffix in (b"\n\n", b"x\n"):
            with self.subTest(suffix=suffix):
                strict = FakeExecutor(config=json.loads(json.dumps(self.RESTARTING)))
                strict.image_suffix = suffix
                with self.assertRaises(pt.PrebuiltTargetError) as raised:
                    self.execute(executor=strict)
                self.assertEqual(raised.exception.code, "gate_command_unavailable")

    def test_a_gate_directory_that_does_not_exist_is_startup_gate_missing(self):
        import shutil
        shutil.rmtree(self.gate_root / "gates")
        executor = FakeExecutor(config=json.loads(json.dumps(self.RESTARTING)))
        with self.assertRaises(pt.PrebuiltTargetError) as raised:
            self.execute(executor=executor)
        self.assertEqual(raised.exception.code, "startup_gate_missing")
        self.assertFalse(any("pull" in call[0] for call in executor.calls))

    def test_the_gate_script_is_the_one_stack_recovery_generates(self):
        argv = ["a b", "c'd", "$X", "plain"]
        import shlex
        expected = ("set -eu\ntrap 'exit 143' TERM INT\nwhile :; do\n  gate_state=blocked\n"
                    "  IFS= read -r gate_state < /run/webapp-recovery/gate || gate_state=blocked\n"
                    "  [ \"$gate_state\" = open ] && break\n  sleep 1\ndone\nexec " + shlex.join(argv)).replace("$", "$$")
        self.assertEqual(pt._gate_script(argv), expected)

    def test_a_missing_or_malformed_gate_state_rejects_before_pull_and_any_activation(self):
        cases = {
            "absent": None,
            "garbage": b"garbage\n",
            "state only, no metadata (the pre-fix format)": b"open\n",
            "metadata is not an object": b"open\n[1]\n",
            "metadata is not json": b"open\nnot-json\n",
            "unknown state": b"closed\n" + self.GATE_METADATA.encode() + b"\n",
            "another project": ("open\n" + self.GATE_METADATA.replace('"project":"sample"', '"project":"other"') + "\n").encode(),
            "no project key": b'open\n{"app":"sample"}\n',
            "oversized": b"open\n" + b'{"project":"sample","pad":"' + b"x" * 5000 + b'"}\n',
            "not utf-8": b"open\n\xff\xfe\n",
        }
        for label, content in cases.items():
            with self.subTest(case=label):
                gate = self.gate_root / "gates" / "sample" / "gate"
                gate.unlink(missing_ok=True)
                if content is not None:
                    self.write_gate(raw=content)
                executor = FakeExecutor(config=json.loads(json.dumps(self.RESTARTING)))
                with self.assertRaises(pt.PrebuiltTargetError) as raised:
                    self.execute(executor=executor)
                self.assertEqual(raised.exception.code, "startup_gate_missing")
                commands = [call[0] for call in executor.calls]
                self.assertFalse(any("pull" in command or "up" in command for command in commands))
                self.assert_private_temp_empty()

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_a_writable_gate_file_or_a_world_writable_gate_directory_is_refused_like_recovery_refuses_it(self):
        for label, change in (
                ("group-writable file", lambda gate: gate.chmod(0o664)),
                ("world-writable file", lambda gate: gate.chmod(0o666)),
                ("world-writable directory", lambda gate: gate.parent.chmod(0o777))):
            with self.subTest(case=label):
                gate = self.write_gate("open")
                gate.parent.chmod(0o775)
                change(gate)
                executor = FakeExecutor(config=json.loads(json.dumps(self.RESTARTING)))
                with self.assertRaises(pt.PrebuiltTargetError) as raised:
                    self.execute(executor=executor)
                self.assertEqual(raised.exception.code, "startup_gate_missing")
                self.assertFalse(any("pull" in call[0] for call in executor.calls))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs mkfifo")
    def test_a_fifo_or_a_symlink_in_place_of_the_gate_file_is_refused_without_hanging(self):
        gate = self.gate_root / "gates" / "sample" / "gate"
        for label in ("fifo", "symlink"):
            with self.subTest(case=label):
                gate.unlink(missing_ok=True)
                if label == "fifo":
                    os.mkfifo(gate)
                else:
                    target = self.root / "elsewhere"
                    target.write_text("open\n" + self.GATE_METADATA + "\n", encoding="utf-8")
                    gate.symlink_to(target)
                outcome = []

                def attempt():
                    try:
                        pt._require_gate_state("sample")
                        outcome.append("accepted")
                    except pt.PrebuiltTargetError as error:
                        outcome.append(error.code)

                worker = threading.Thread(target=attempt, daemon=True)
                worker.start()
                worker.join(5)
                self.assertFalse(worker.is_alive(), "the gate check must never block on the file type")
                self.assertEqual(outcome, ["startup_gate_missing"])

    def test_a_blocked_gate_rejects_before_pull_because_gated_containers_would_wait_after_the_old_ones_are_gone(self):
        self.write_gate("blocked")
        executor = FakeExecutor(config=json.loads(json.dumps(self.RESTARTING)))
        with self.assertRaises(pt.PrebuiltTargetError) as raised:
            self.execute(executor=executor)
        self.assertEqual(raised.exception.code, "startup_gate_blocked")
        self.assertFalse(any("pull" in call[0] or "up" in call[0] for call in executor.calls))

    def test_a_deploy_restart_policy_without_a_restart_key_is_gated_too(self):
        config = {"services": {
            "web": {"image": IMAGE, "deploy": {"restart_policy": {"condition": "any"}}},
            "worker": {"image": IMAGE, "deploy": {"restart_policy": {"condition": "none"}}},
            "db": {"image": SIDECAR}}}
        executor = FakeExecutor(config=config)
        self.execute(executor=executor)
        deployed = self.deployed(executor)["services"]
        self.assertEqual(deployed["web"]["entrypoint"][3], "webapp-recovery-gate-v1")
        self.assertNotIn("entrypoint", deployed["worker"])

    def test_an_image_without_a_command_fails_closed_before_up(self):
        executor = FakeExecutor(config=json.loads(json.dumps(self.RESTARTING)))
        executor.image_commands[IMAGE] = ([], [])
        with self.assertRaises(pt.PrebuiltTargetError) as raised:
            self.execute(executor=executor)
        self.assertEqual(raised.exception.code, "gate_command_unavailable")
        self.assertFalse(any("up" in call[0] for call in executor.calls))

    def test_the_retained_labelled_configuration_is_the_gated_one_and_nothing_else_remains(self):
        executor = FakeExecutor(config=json.loads(json.dumps(self.RESTARTING)))
        self.execute(executor=executor)
        configuration = executor.activated
        self.assertEqual(list(configuration.parent.iterdir()), [configuration])
        self.assertEqual(configuration.parent.parent, self.tmp)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(configuration.stat().st_mode), 0o600)
        self.assertEqual(self.deployed(executor)["services"]["web"]["entrypoint"][3], "webapp-recovery-gate-v1")

    def test_a_gated_configuration_that_does_not_reload_identically_is_refused_before_up(self):
        class Drifting(FakeExecutor):
            def run(self, argv, **kwargs):
                result = super().run(argv, **kwargs)
                if "config --format json" in " ".join(argv) and "--env-file" not in argv and self.image_inspected:
                    data = json.loads(result.stdout)
                    data["services"]["web"]["environment"] = {"DRIFT": "1"}
                    return pt._CommandResult(0, json.dumps(data).encode())
                return result

        executor = Drifting(config=json.loads(json.dumps(self.RESTARTING)))
        with self.assertRaises(pt.PrebuiltTargetError) as raised:
            self.execute(executor=executor)
        self.assertEqual(raised.exception.code, "compose_configuration_not_reusable")
        self.assertFalse(any("up" in call[0] for call in executor.calls))


class SubprocessAdapterTests(unittest.TestCase):
    def test_stalled_pipe_reader_cannot_block_cleanup_or_spawn_more_readers(self):
        read_fd, write_fd = os.pipe()
        made, errors, done = [], [], threading.Event()
        class Process:
            def __init__(self, *_args, **kwargs):
                self.stdout = os.fdopen(read_fd, "rb", buffering=kwargs.get("bufsize", -1))
                self.returncode = None
            def poll(self): return None
            def kill(self): pass
            def wait(self, timeout=None):
                if timeout is None: raise AssertionError("unbounded wait")
                raise subprocess.TimeoutExpired("synthetic", timeout)
        def popen(*args, **kwargs):
            process = Process(*args, **kwargs); made.append(process); return process
        def run():
            try: pt._SubprocessExecutor().run(("docker", "inspect"), cwd="/tmp", env={}, timeout=.03, capture=True)
            except pt.PrebuiltTargetError as exc: errors.append(exc.code)
            finally: done.set()
        with patch.object(pt.subprocess, "Popen", side_effect=popen) as factory:
            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            try:
                self.assertTrue(done.wait(.5), "closing a buffered pipe must not wait on its reader lock")
                self.assertEqual(errors, ["command_timeout"])
                self.assertTrue(made[0].stdout.closed)
                with self.assertRaisesRegex(pt.PrebuiltTargetError, "command_reader_busy"):
                    pt._SubprocessExecutor().run(("docker", "inspect"), cwd="/tmp", env={}, timeout=.1, capture=True)
                self.assertEqual(factory.call_count, 1)
            finally:
                os.close(write_fd)
                thread.join(1)
                self.assertTrue(pt._PROCESS_READER_GATE.acquire(timeout=1))
                pt._PROCESS_READER_GATE.release()

    def test_default_adapter_uses_no_shell_suppresses_stderr_and_bounds_capture(self):
        class FakeProcess:
            def __init__(self, argv, **kwargs):
                self.argv, self.kwargs = argv, kwargs
                self.stdout = io.BytesIO(b'{"safe":true}') if kwargs["stdout"] == subprocess.PIPE else None
                self.returncode = 0
                self.killed = False
                self.closed = False
            def poll(self): return self.returncode
            def wait(self, timeout=None): return self.returncode
            def kill(self): self.killed = True

        made = []

        def popen(argv, **kwargs):
            process = FakeProcess(argv, **kwargs)
            made.append(process)
            return process

        with patch.object(pt.subprocess, "Popen", popen):
            result = pt._SubprocessExecutor().run(
                ("docker", "compose", "config", "--format", "json"), cwd="/tmp/app",
                env={"PATH": "/usr/bin", "DOCKER_CONFIG": "/private/docker"}, timeout=2, capture=True,
            )
        self.assertEqual(result.stdout, b'{"safe":true}')
        self.assertFalse(made[0].kwargs["shell"])
        self.assertIs(made[0].kwargs["stderr"], subprocess.DEVNULL)
        self.assertIs(made[0].kwargs["stdin"], subprocess.DEVNULL)
        self.assertTrue(made[0].kwargs["close_fds"])
        self.assertTrue(made[0].stdout.closed)

    def test_default_adapter_timeout_kills_and_waits(self):
        class FakeProcess:
            def __init__(self, *_args, **kwargs):
                self.kwargs = kwargs
                self.stdout = io.BytesIO(b"") if kwargs["stdout"] == subprocess.PIPE else None
                self.calls = 0
                self.returncode = None
                self.did_kill = False
                self.did_wait = False
            def poll(self): return self.returncode
            def wait(self, timeout=None):
                self.did_wait = True
                if self.returncode is None:
                    self.returncode = -9
                return self.returncode
            def kill(self): self.did_kill = True; self.returncode = -9

        processes = []
        def popen(*args, **kwargs):
            item = FakeProcess(*args, **kwargs); processes.append(item); return item
        with patch.object(pt.subprocess, "Popen", popen), patch.object(pt.time, "monotonic", side_effect=[0, 2]):
            with self.assertRaises(pt.PrebuiltTargetError):
                pt._SubprocessExecutor().run(("docker", "compose", "pull"), cwd="/tmp", env={"PATH": "/usr/bin"}, timeout=0.1)
        self.assertTrue(processes[0].did_kill)
        self.assertTrue(processes[0].did_wait)

    def test_adapter_overflow_timeout_and_failed_child_close_owned_pipes_with_bounded_wait(self):
        for mode in ("overflow", "timeout", "failure"):
            made = []
            class Process:
                def __init__(self, *_args, **_kwargs):
                    self.stdout = io.BytesIO(b"x"*(pt.MAX_METADATA_BYTES+1) if mode == "overflow" else b"private-output")
                    self.returncode = 7 if mode == "failure" else None
                    self.kills, self.waits = 0, []
                def poll(self): return self.returncode
                def kill(self): self.kills += 1
                def wait(self, timeout=None):
                    self.waits.append(timeout)
                    if self.returncode is None:
                        raise subprocess.TimeoutExpired("synthetic-child", timeout)
                    return self.returncode
            def popen(*args, **kwargs):
                child = Process(*args, **kwargs); made.append(child); return child
            with patch.object(pt.subprocess, "Popen", side_effect=popen):
                if mode == "failure":
                    result = pt._SubprocessExecutor().run(("docker", "inspect"), cwd="/tmp", env={}, timeout=1, capture=True)
                    self.assertEqual(result.returncode, 7)
                else:
                    with self.assertRaises(pt.PrebuiltTargetError) as caught:
                        pt._SubprocessExecutor().run(("docker", "inspect"), cwd="/tmp", env={},
                            timeout=.02 if mode == "timeout" else 1, capture=True)
                    self.assertEqual(str(caught.exception), "command_timeout" if mode == "timeout" else "command_metadata_too_large")
                    self.assertGreater(made[0].kills, 0)
                self.assertTrue(made[0].stdout.closed)
                self.assertTrue(made[0].waits)
                self.assertTrue(all(type(t) in (int,float) and 0 <= t <= 1 for t in made[0].waits))


class ApprovedHostMountTests(TargetFixture):
    def setUp(self):
        super().setUp()
        self.data = self.root / "data"
        self.data.mkdir()
        self.mount = pt.HostMount("web", str(self.data), "/data", "rw")
        self.target = replace(self.target, host_mounts=(self.mount,))

    def rendered(self, **changes):
        bind = {"type": "bind", "source": str(self.data), "target": "/data",
                "read_only": False, "bind": {"create_host_path": False}}
        bind.update(changes)
        return {"services": {"web": {"volumes": [bind, {"type": "volume", "source": "media", "target": "/media"}]}},
                "volumes": {"media": {}}}

    def test_approved_mount_and_named_volume(self):
        pt._validate_target(self.target, IDENTITY)
        snapshots, _ = pt._private_inputs(self.target, self.app, self.job / "runtime-input.txt", self.docker, self.tmp)
        pt._check_snapshots(snapshots)
        pt._validate_rendered_mounts(self.rendered(), self.target)

    def test_approved_read_only_mount_and_named_volume(self):
        mount = replace(self.mount, mode="ro")
        target = replace(self.target, host_mounts=(mount,))
        pt._validate_target(target, IDENTITY)
        snapshots, _ = pt._private_inputs(target, self.app, self.job / "runtime-input.txt", self.docker, self.tmp)
        pt._check_snapshots(snapshots)
        pt._validate_rendered_mounts(self.rendered(read_only=True), target)

    def test_replaced_approved_mount_is_rejected(self):
        snapshots, _ = pt._private_inputs(self.target, self.app, self.job / "runtime-input.txt", self.docker, self.tmp)
        self.data.rename(self.root / "original-data")
        self.data.mkdir()
        with self.assertRaises(pt.PrebuiltTargetError) as raised:
            pt._check_snapshots(snapshots)
        self.assertEqual(raised.exception.code, "target_path_replaced")

    def test_rendered_mount_must_match_exactly_and_never_create_source(self):
        for change in ({"target": "/other"}, {"read_only": True}, {"source": str(self.root / "other")},
                       {"bind": {"create_host_path": True}}, {"bind": {}}, {"type": "tmpfs"}):
            with self.subTest(change=change), self.assertRaises(pt.PrebuiltTargetError):
                pt._validate_rendered_mounts(self.rendered(**change), self.target)
        with self.assertRaises(pt.PrebuiltTargetError):
            pt._validate_rendered_mounts(self.rendered(), replace(self.target, host_mounts=()))
        config = self.rendered()
        config["volumes"]["media"] = {"driver_opts": {"type": "none", "device": "/etc", "o": "bind"}}
        with self.assertRaises(pt.PrebuiltTargetError):
            pt._validate_rendered_mounts(config, self.target)

    def test_protected_missing_and_symlink_sources_are_rejected(self):
        for source in (self.app / "data", self.job, self.docker, self.tmp, self.root, Path("/run/secrets")):
            with self.subTest(source=source), self.assertRaises(pt.PrebuiltTargetError):
                pt._validate_target(replace(self.target, host_mounts=(replace(self.mount, source=str(source)),)), IDENTITY)
        missing = replace(self.target, host_mounts=(replace(self.mount, source=str(self.root / "missing")),))
        with self.assertRaises(pt.PrebuiltTargetError):
            pt._private_inputs(missing, self.app, self.job / "runtime-input.txt", self.docker, self.tmp)
        if os.name != "nt":
            link = self.root / "link"
            link.symlink_to(self.data, target_is_directory=True)
            linked = replace(self.target, host_mounts=(replace(self.mount, source=str(link)),))
            with self.assertRaises(pt.PrebuiltTargetError):
                pt._private_inputs(linked, self.app, self.job / "runtime-input.txt", self.docker, self.tmp)

    def test_gate_destination_cannot_be_shadowed(self):
        for destination in ("/run", "/run/webapp-recovery", "/run/webapp-recovery/gate"):
            with self.subTest(destination=destination), self.assertRaises(pt.PrebuiltTargetError):
                pt._validate_target(replace(self.target, host_mounts=(replace(self.mount, destination=destination),)), IDENTITY)

    def test_rendered_gate_shadowing_rejected_before_pull(self):
        for kind in ("volume", "bind"):
            for destination in ("/run", "/run/webapp-recovery", "/run/webapp-recovery/gate"):
                with self.subTest(kind=kind, destination=destination):
                    config = FakeExecutor().config
                    mount = {"type": kind, "source": "media" if kind == "volume" else str(self.data),
                             "target": destination}
                    if kind == "bind":
                        mount.update(read_only=False, bind={"create_host_path": False})
                    config["services"]["web"]["volumes"] = [mount]
                    config["volumes"] = {"media": {}}
                    executor = FakeExecutor(config=config)
                    with self.assertRaises(pt.PrebuiltTargetError) as raised:
                        self.execute(executor=executor, target=replace(self.target, host_mounts=()))
                    self.assertEqual(raised.exception.code, "compose_mounts_invalid")
                    self.assertEqual(len(executor.calls), 1)
                    self.assertIn("config", executor.calls[0][0])
                    self.assertFalse(any("pull" in call[0] for call in executor.calls))

        config = FakeExecutor().config
        config["services"]["web"]["volumes"] = self.rendered()["services"]["web"]["volumes"]
        config["volumes"] = {"media": {}}
        executor = FakeExecutor(config=config)
        self.execute(executor=executor)
        self.assertTrue(any("pull" in call[0] for call in executor.calls))

    def test_execution_checks_mounts_before_pull(self):
        config = FakeExecutor().config
        config["services"]["web"]["volumes"] = self.rendered()["services"]["web"]["volumes"]
        config["volumes"] = {"media": {}}
        executor = FakeExecutor(config=config)
        self.execute(executor=executor)
        self.assertTrue(any("pull" in call[0] for call in executor.calls))
        config["services"]["web"]["volumes"][0]["target"] = "/other"
        executor = FakeExecutor(config=config)
        with self.assertRaises(pt.PrebuiltTargetError):
            self.execute(executor=executor)
        self.assertFalse(any("pull" in call[0] for call in executor.calls))


if __name__ == "__main__":
    unittest.main(verbosity=2)
