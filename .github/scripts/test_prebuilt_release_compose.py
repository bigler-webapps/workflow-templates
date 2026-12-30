"""Offline tests for admitting the compose file an image release carries."""

from __future__ import annotations

import base64
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
import sys
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parent))
import prebuilt_release_compose as rc
from test_prebuilt_target import IDENTITY, IMAGE, NAMESPACE, SIDECAR, FakeExecutor, TargetFixture, pt


PAYLOAD = (f"services:\r\n  web:\r\n    image: {NAMESPACE}\r\n  worker:\r\n    image: {NAMESPACE}\r\n"
           f"  db:\r\n    image: {SIDECAR}\r\n").encode("ascii")
SHA256 = hashlib.sha256(PAYLOAD).hexdigest()
REVIEWED = SIDECAR.partition("@")[0] + "@sha256:" + "c" * 64


def labels(payload=PAYLOAD, digest=None):
    return {rc.LABEL_PAYLOAD: base64.b64encode(payload).decode("ascii"),
            rc.LABEL_SHA256: digest or hashlib.sha256(payload).hexdigest(),
            rc.LABEL_ENVIRONMENT: "staging", rc.LABEL_SOURCE: IDENTITY.sha}


def without(label):
    return {key: value for key, value in labels().items() if key != label}


def postgres(major, version):
    return {"Env": [f"PG_MAJOR={major}", f"PG_VERSION={version}"], "Labels": None}


class ReleaseExecutor(FakeExecutor):
    def __init__(self, *, image_labels=None, images=None, **kwargs):
        super().__init__(**kwargs)
        self.configs = {IMAGE: {"Env": [], "Labels": labels() if image_labels is None else image_labels},
                        **(images or {})}
        self.rendered_files = []

    def run(self, argv, *, cwd, env, timeout, capture=False):
        if argv[3:5] == ("image", "inspect") and "{{json .Config}}" in argv:
            self.calls.append((argv, cwd, dict(env), timeout, capture))
            if argv[-1] not in self.configs:
                return pt._CommandResult(1, b"")
            return pt._CommandResult(0, json.dumps(self.configs[argv[-1]]).encode() + b"\n\n")
        if "config" in argv and "--env-file" in argv:
            path = Path(cwd) / argv[argv.index("--file") + 1]
            self.rendered_files.append((path, path.read_bytes()))
        return super().run(argv, cwd=cwd, env=env, timeout=timeout, capture=capture)


def stack_commands(executor):
    """The commands that pull, start or enter the application stack."""
    return [call[0] for call in executor.calls
            if call[0][3] == "compose" and {"pull", "up", "exec"} & set(call[0])]


def normalized(executor):
    return [tuple(re.sub(r"(prebuilt-target-config-sample-)[a-z0-9_]{8}", r"\1X", part) for part in call[0])
            for call in executor.calls]


class ReleaseFixture(TargetFixture):
    def setUp(self):
        super().setUp()
        self.reports = []
        self.judged = []

    def policy(self, *admissions, enforce=True, judge=None, required=None, **kwargs):
        def admit(payload):
            self.judged.append(payload)
            return admissions or (rc.ComposeAdmission("current"),)
        return rc.ComposePolicy(enforce, None if required else judge or admit,
                                lambda *report: self.reports.append(report), required, **kwargs)

    def assert_stopped(self, code, executor, policy):
        self.reports.clear()
        with self.assertRaises(pt.PrebuiltTargetError) as raised:
            self.execute(executor=executor, compose_policy=policy)
        self.assertEqual(raised.exception.code, code)
        self.assertEqual([report[0] for report in self.reports], [code])
        self.assertEqual(stack_commands(executor), [])
        self.assert_private_temp_empty()


class ReleaseFileTests(ReleaseFixture):
    def test_image_labels_refuse_even_after_release_admission(self):
        executor = ReleaseExecutor()
        executor.configs[IMAGE]["Labels"]["Traefik.enable"] = "true"
        executor.image_labels[IMAGE] = executor.configs[IMAGE]["Labels"]
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "^compose_banned_setting$"):
            self.execute(executor=executor, compose_policy=self.policy())
        self.assertEqual([cmd[-1] for cmd in stack_commands(executor)], ["pull"])
        self.assertIsNone(executor.activated)


    def test_the_judged_bytes_are_the_ones_rendered(self):
        executor = ReleaseExecutor()
        result = self.execute(executor=executor, compose_policy=self.policy())
        path, rendered = executor.rendered_files[0]
        self.assertEqual((self.judged, rendered), ([PAYLOAD], PAYLOAD))
        self.assertEqual((path.name, path.parent.parent), ("compose.yaml", self.tmp))
        self.assertFalse(path.exists())
        self.assertEqual(executor.calls[0][0][3:], ("pull", IMAGE))
        self.assertEqual((result.compose_sha256, result.services), (SHA256, ("db", "web", "worker")))
        self.assertEqual(self.reports, [("admitted", SHA256, ("current",))])
        self.assert_retained_configuration(executor)

    def test_a_file_that_does_not_belong_to_its_hash_is_refused(self):
        changed = labels(PAYLOAD.replace(b"web", b"wex"), SHA256)
        oversized = labels(PAYLOAD + b"#" * rc.MAX_RELEASE_COMPOSE_BYTES)
        cases = {"another image's hash": labels(digest=hashlib.sha256(b"other").hexdigest()),
                 "changed byte": changed, "oversized": oversized,
                 "missing payload": without(rc.LABEL_PAYLOAD), "missing hash": without(rc.LABEL_SHA256),
                 "missing environment": without(rc.LABEL_ENVIRONMENT), "missing source": without(rc.LABEL_SOURCE),
                 "wrong environment": {**labels(), rc.LABEL_ENVIRONMENT: "production"},
                 "wrong commit": {**labels(), rc.LABEL_SOURCE: "f" * 40},
                 "only an inherited label": {rc.LABEL_SOURCE: "f" * 40},
                 "all empty": dict.fromkeys(labels(), ""), "one empty label": {rc.LABEL_PAYLOAD: ""},
                 "not canonical": {**labels(), rc.LABEL_PAYLOAD: labels()[rc.LABEL_PAYLOAD] + "\n"}}
        for name, value in cases.items():
            with self.subTest(name):
                self.assert_stopped("compose_release_invalid", ReleaseExecutor(image_labels=value), self.policy())
        self.assertEqual(self.judged, [])

    def test_an_image_without_a_file_runs_the_approved_files_unless_a_file_is_required(self):
        for policy in (self.policy(required=SHA256), self.policy(require_release_file=True)):
            self.assert_stopped("compose_release_invalid", ReleaseExecutor(image_labels={}), policy)
        self.reports.clear()
        executor = ReleaseExecutor(image_labels={})
        result = self.execute(executor=executor, compose_policy=self.policy())
        self.assertEqual((result.compose_sha256, result.compose_source), (None, "approved"))
        self.assertEqual(executor.rendered_files[0][0], self.app / "compose.yaml")
        self.assertEqual(self.reports, [("no_release_file", None, ())])

    def test_judge_and_report_failures_stop_before_the_stack(self):
        def raises(error):
            def judge(payload):
                raise error
            return judge
        for code, judge in (("compose_judge_failed", raises(RuntimeError("private"))),
                            ("compose_approval_required", lambda payload: ()),
                            ("compose_approval_required", lambda payload: ["current"])):
            with self.subTest(code=code):
                self.assert_stopped(code, ReleaseExecutor(), self.policy(judge=judge))

        # A failure of the file surfaces as a compose code; the report keeps the original one.
        self.reports.clear()
        executor = ReleaseExecutor()
        executor.config["services"].pop("db")
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "^compose_release_invalid$"):
            self.execute(executor=executor, compose_policy=self.policy())
        self.assertEqual([report[0] for report in self.reports], ["compose_services_mismatch"])

        def broken(*report):
            raise RuntimeError("report")
        executor = ReleaseExecutor()
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "^compose_report_failed$"):
            self.execute(executor=executor, compose_policy=replace(self.policy(), report=broken))
        self.assertEqual(stack_commands(executor), [])

    def test_each_fixed_ban_holds_although_the_judge_admits_the_file(self):
        port = {"mode": "ingress", "host_ip": "127.0.0.1", "published": "8080", "target": 80, "protocol": "tcp"}
        allowed = {"published_ports": (("web", "127.0.0.1:8080:80/tcp"),), "external_networks": ("edge",)}
        bans = [("privileged", True), ("privileged", "false"), ("cap_add", ["SYS_ADMIN"]),
                ("devices", [{"source": "/dev/kvm"}]), ("device_cgroup_rules", ["c 1:3 rwm"]),
                ("cgroup_parent", "system.slice"), ("userns_mode", "host"), ("volumes_from", ["db"]),
                ("post_start", [{"command": ["id"]}]), ("pre_stop", [{"command": ["id"]}]),
                ("security_opt", ["no-new-privileges:true", "seccomp:unconfined"]), ("network_mode", "host"),
                ("pid", "container:other"), ("ipc", "host"), ("uts", "host"), ("cgroup", "host"),
                ("ports", [{**port, "published": "8081"}]), ("ports", [{**port, "host_ip": "0.0.0.0"}]),
                ("ports", [{**port, "mode": "host"}]), ("gpus", [{"count": -1}]), ("runtime", "nvidia"),
                ("deploy", {"resources": {"reservations": {"devices": [{"capabilities": ["gpu"]}]}}}),
                ("deploy", []), ("deploy", {"resources": None}), ("deploy", {"resources": {"reservations": "all"}})]
        for key, value in bans:
            with self.subTest(key=key, value=value):
                executor = ReleaseExecutor()
                executor.config["services"]["web"][key] = value
                self.assert_stopped("compose_banned_setting", executor, self.policy(**allowed))
        executor = ReleaseExecutor()
        executor.config["networks"] = {"outside": {"name": "other", "external": True}}
        self.assert_stopped("compose_banned_setting", executor, self.policy(**allowed))

        executor = ReleaseExecutor()
        executor.config["services"]["web"].update(
            ports=[port], security_opt=["no-new-privileges:true"], privileged=False,
            deploy={"resources": {"reservations": {"memory": "1"}}})
        executor.config["networks"] = {"outside": {"name": "edge", "external": True}}
        self.execute(executor=executor, compose_policy=self.policy(**allowed))

    def test_a_new_foreign_digest_needs_the_same_major_and_no_older_version(self):
        admission = rc.ComposeAdmission("current", ((REVIEWED, SIDECAR),))
        old = postgres(16, "16.4-1.pgdg120+1")
        refused = {"other major": postgres(17, "17.0"), "older": postgres(16, "16.3"),
                   "unreadable version": postgres(16, "latest"), "no version": {"Env": [], "Labels": None},
                   "unreadable image": None}
        for name, new in refused.items():
            with self.subTest(name):
                images = {REVIEWED: old, **({SIDECAR: new} if new else {})}
                self.assert_stopped("compose_approval_required", ReleaseExecutor(images=images),
                                    self.policy(admission))
        foreign = "ghcr.io/library/other@sha256:" + "c" * 64
        self.assert_stopped("compose_approval_required", ReleaseExecutor(images={foreign: old, SIDECAR: old}),
                            self.policy(rc.ComposeAdmission("current", ((foreign, SIDECAR),))))
        for name, new in (("same", postgres(16, "16.4")), ("newer", postgres(16, "16.10"))):
            with self.subTest(name):
                executor = ReleaseExecutor(images={REVIEWED: old, SIDECAR: new})
                self.execute(executor=executor, compose_policy=self.policy(admission))
                self.assertNotIn("run", [part for call in executor.calls for part in call[0]])
        # one of two anchors is enough on its own
        self.reports.clear()
        self.execute(executor=ReleaseExecutor(), compose_policy=self.policy(admission, rc.ComposeAdmission("next")))
        self.assertEqual(self.reports, [("admitted", SHA256, ("next",))])

    def test_a_timeout_on_a_foreign_image_is_not_an_unreadable_image(self):
        class SlowRegistry(ReleaseExecutor):
            def run(self, argv, **options):
                if "pull" in argv and SIDECAR in argv:
                    raise pt.PrebuiltTargetError("command_timeout")
                return super().run(argv, **options)

        self.assert_stopped("command_timeout", SlowRegistry(images={REVIEWED: postgres(16, "16.4")}),
                            self.policy(rc.ComposeAdmission("current", ((REVIEWED, SIDECAR),))))

    def test_version_sources_other_than_postgres(self):
        def env(value):
            return {"Env": [value]}

        def label(value):
            return {"Labels": {"org.opencontainers.image.version": value}}
        for old, new, proven in (
                (env("REDIS_VERSION=7.2"), env("REDIS_VERSION=7.2.1"), True),
                (env("CADDY_VERSION=v2.8.4"), env("CADDY_VERSION=v2.8.3"), False),
                (label("1.2"), label("1.2.0"), True), (label("1.2"), label("2.0"), False),
                (label("edge"), label("edge"), False), (postgres(16, "16.1"), label("16.2"), False),
                ({**env("REDIS_VERSION=7.2"), **label("7.2")}, label("7.2.1"), False),
                (label("17.0"), label("17~rc1"), False), (label("2.8.3"), label("2.8.4-beta.1"), False),
                (label("1.2.3"), label("1.2.3-alpine"), True),
                (label("17.0"), label("17~exp1"), False), (label("2.8.4"), label("2.8.4-prerelease.1"), False),
                (label("2.8.4"), label("2.8.4-development"), False),
                (label("1.2.3"), label("1.2.3-bookworm"), True),
                (postgres(16, "16.4-1.pgdg120+1"), postgres(16, "16.4-1.pgdg120+1"), True)):
            with self.subTest(old=old, new=new):
                self.assertIs(rc.version_proven(old, new), proven)


class ShadowAndRecordedTests(ReleaseFixture):
    def test_without_a_policy_the_commands_are_unchanged(self):
        plain, explicit = ReleaseExecutor(), ReleaseExecutor()
        self.execute(executor=plain)
        self.execute(executor=explicit, compose_policy=None)
        self.assertEqual(normalized(plain), normalized(explicit))
        self.assertFalse(any(call[0][3] == "pull" for call in plain.calls))
        # The label check of every image is the only image inspection: no release file is read.
        self.assertEqual({call[0][-2] for call in plain.calls if call[0][3] == "image"}, {"{{json .Config.Labels}}\n"})

    def test_a_shadow_run_leaves_the_pinned_deploy_as_it_was(self):
        pinned = ReleaseExecutor()
        self.execute(executor=pinned)
        def refuse(payload):
            raise RuntimeError("private")
        for code, options, judge in (
                ("admitted", {}, None),
                ("compose_release_invalid", {"image_labels": labels(digest="f" * 64)}, None),
                ("compose_judge_failed", {}, refuse),
                ("command_failed", {"fail_at": lambda a: a[3] == "pull"}, None)):
            with self.subTest(code):
                self.reports.clear()
                policy = self.policy(enforce=False, judge=judge)
                executor = ReleaseExecutor(**options)
                result = self.execute(executor=executor, compose_policy=policy)
                self.assertEqual((result.compose_sha256, result.compose_source), (None, None))
                self.assertEqual([report[0] for report in self.reports], [code])
                self.assertEqual(normalized(executor)[-len(pinned.calls):], normalized(pinned))
                self.assertTrue(all(path.name.startswith("prebuilt-target-config-") for path in self.tmp.iterdir()))

    def test_recreate_runs_the_recorded_file(self):
        images = {"web": IMAGE, "worker": IMAGE}
        # the file names the services, not the policy's list
        target = replace(self.target, image_services=("web",))

        def recreate(executor, required, released=images):
            return pt.execute_image_recreate(
                expected_identity=IDENTITY, released_images=released, target=target, executor=executor,
                compose_policy=self.policy(required=required))
        executor = ReleaseExecutor()
        result = recreate(executor, SHA256)
        self.assertEqual((result.compose_sha256, result.services), (SHA256, ("db", "web", "worker")))
        self.assertEqual(executor.rendered_files[0][1], PAYLOAD)
        self.assertFalse(any(call[0][3] == "pull" for call in executor.calls))
        self.assertEqual(self.judged, [])
        # the recorded service names need not match the file's
        self.assertEqual(recreate(ReleaseExecutor(), SHA256, {"web": IMAGE}).services, ("db", "web", "worker"))
        executor = ReleaseExecutor()
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "^compose_release_invalid$"):
            recreate(executor, "f" * 64)
        self.assertEqual(stack_commands(executor), [])

    def test_recreate_names_only_a_namespace_without_a_record_as_an_image_mismatch(self):
        extra = "ghcr.io/bigler-webapps/sample-java-backend"
        target = replace(self.target, additional_image_services=(("java", "java", extra),))
        for code, image in (("compose_image_mismatch", extra), ("compose_release_invalid", "redis:7")):
            with self.subTest(code):
                payload = PAYLOAD + f"  java:\r\n    image: {image}\r\n".encode("ascii")
                executor = ReleaseExecutor(image_labels=labels(payload))
                with self.assertRaisesRegex(pt.PrebuiltTargetError, f"^{code}$"):
                    pt.execute_image_recreate(
                        expected_identity=IDENTITY, released_images={"web": IMAGE}, target=target,
                        executor=executor, compose_policy=self.policy(required=hashlib.sha256(payload).hexdigest()))
                self.assertEqual(stack_commands(executor), [])


class ExecutorPolicyTests(ReleaseFixture):
    def test_a_deploy_runs_the_services_of_the_file_not_those_of_the_target(self):
        executor = ReleaseExecutor()
        result = self.execute(executor=executor, compose_policy=self.policy(),
                              target=replace(self.target, image_services=("web",)))
        self.assertEqual((result.services, result.compose_source), (("db", "web", "worker"), "release"))
        self.assertTrue(any("up" in call[0] for call in executor.calls))

    def test_a_leftover_release_file_in_an_older_configuration_is_cleaned_up(self):
        older = self.tmp / "prebuilt-target-config-sample-abcdefgh"
        older.mkdir(mode=0o700)
        for name in ("compose.yaml", "override.yaml"):
            (older / name).write_bytes(PAYLOAD)
            (older / name).chmod(0o600)
        self.execute(executor=ReleaseExecutor(), compose_policy=self.policy())
        self.assertFalse(older.exists())

    def test_an_invalid_policy_is_refused_before_any_command(self):
        valid = self.policy()
        control = self.target.compose[0]
        cases = {
            "shadow with a recorded hash": (replace(valid, enforce=False, required_sha256=SHA256), self.target),
            "no judge without a recorded hash": (replace(valid, judge=None), self.target),
            "port without protocol": (replace(valid, published_ports=(("web", "8080:80"),)), self.target),
            "ports not a tuple": (replace(valid, published_ports=[]), self.target),
            "network name": (replace(valid, external_networks=("not valid",)), self.target),
            "two controls": (valid, replace(self.target, compose=(control, replace(control, filename="more.yaml")))),
            "override name": (valid, replace(self.target, compose=(replace(control, filename="override.yaml"),))),
        }
        for name, (policy, target) in cases.items():
            with self.subTest(name):
                executor = ReleaseExecutor()
                with self.assertRaisesRegex(pt.PrebuiltTargetError, "^compose_policy_invalid$"):
                    self.execute(executor=executor, compose_policy=policy, target=target)
                self.assertEqual(executor.calls, [])


if __name__ == "__main__":
    unittest.main()
