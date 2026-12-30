"""Offline contract tests for recreating an immutable image release."""
import json
import os
from dataclasses import replace
from pathlib import Path
from unittest import skipIf
from unittest.mock import patch

import test_prebuilt_target as existing

pt = existing.pt
IMAGE = existing.IMAGE
SIDECAR = existing.SIDECAR
EXTRA = "ghcr.io/bigler-webapps/sample-worker@sha256:" + "c" * 64


class RecreateExecutor(existing.FakeExecutor):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.config = {"services": {
            "web": {"image": IMAGE}, "worker": {"image": EXTRA},
            "db": {"image": SIDECAR},
        }}
        self.ps = [
            {"ID": "a" * 64, "Project": "sample", "Service": "web", "State": "running", "Health": "healthy", "ExitCode": 0},
            {"ID": "c" * 64, "Project": "sample", "Service": "worker", "State": "exited", "Health": "", "ExitCode": 0},
            {"ID": "d" * 64, "Project": "sample", "Service": "db", "State": "running", "Health": "healthy", "ExitCode": 0},
        ]
        self.inspect = lambda s: (
            {"web": IMAGE, "worker": EXTRA, "db": SIDECAR}[s],
            "exited" if s == "worker" else "running", False,
            None if s == "worker" else "healthy", "sample", s)
        self.rendered_inputs = []
        self.overrides = []

    def run(self, argv, *, cwd, env, timeout, capture=False):
        if "config" in argv and "--env-file" in argv:
            self.rendered_inputs.append(Path(argv[argv.index("--env-file") + 1]).read_text())
            override = Path(argv[argv.index("--env-file") - 1])
            self.overrides.append(override.read_text())
            self.config["services"]["web"]["environment"] = {"DELIVERED": self.rendered_inputs[-1]}
        return super().run(argv, cwd=cwd, env=env, timeout=timeout, capture=capture)


class RecreateTests(existing.TargetFixture):
    def setUp(self):
        super().setUp()
        self.deploy_target = self.target
        self.target = replace(self.target, image_services=("web",),
            additional_image_services=(("worker", "worker", "ghcr.io/bigler-webapps/sample-worker-backend"),),
            one_shot_services=("worker",))
        self.images = {"web": IMAGE, "worker": EXTRA}

    def recreate(self, executor, **kwargs):
        return pt.execute_image_recreate(expected_identity=existing.IDENTITY,
            released_images=kwargs.pop("released_images", self.images),
            target=kwargs.pop("target", self.target), executor=executor, **kwargs)

    def test_image_labels_refuse_before_recovery_and_first_up(self):
        self.write_gate("blocked")
        for image in (IMAGE, EXTRA, SIDECAR):
            for key in ("TRAefik.enable", "BackUp.volume"):
                with self.subTest(image=image, key=key):
                    executor = RecreateExecutor()
                    executor.image_labels[image] = {key: "private"}
                    events = []
                    with self.assertRaisesRegex(pt.PrebuiltTargetError, "^compose_banned_setting$"):
                        self.recreate(executor, recovery=existing.RecoveryHookTests.Recovery(events))
                    self.assertEqual(events, ["admit"])
                    self.assertFalse(any({"up", "exec", "restart", "stop", "down"} & set(call[0])
                                         for call in executor.calls))

    def test_images_override_activation_and_pull(self):
        executor = RecreateExecutor()
        executor.config["services"]["web"]["labels"] = {"traefik.enable": "true", "backup.volume": "data"}
        result = self.recreate(executor)
        self.assertEqual(result.image, IMAGE)
        self.assertFalse(result.migrated)
        override = executor.overrides[0]
        for name, image in self.images.items():
            self.assertIn(f"  {name}:\n    image: {json.dumps(image)}", override)
        self.assertEqual(override.count("build: !reset null"), 2)
        self.assertEqual(override.count("env_file:"), 2)
        ups = [call[0] for call in executor.calls if "up" in call[0]]
        self.assertEqual(len(ups), 2)
        self.assertEqual(ups[0][-1:], ("db",))
        self.assertEqual(ups[1][-1:], ("web",))
        self.assertIn("--wait", ups[0])
        self.assertNotIn("--wait", ups[1])
        for argv in ups:
            self.assertIn("--no-deps", argv)
            self.assertNotIn("--remove-orphans", argv)
            self.assertNotIn("worker", argv)
            self.assertEqual(argv[argv.index("--pull") + 1], "never")
            self.assertIn("--force-recreate", argv)
            self.assertIn("--no-build", argv)
        runtime = str(self.target.runtime_env_path)
        self.assertEqual(override.count(json.dumps(runtime)), 2)
        self.assertFalse(any("exec" in call[0] for call in executor.calls))
        pulls = [call[0] for call in executor.calls if "pull" in call[0] and "up" not in call[0]]
        self.assertEqual(len(pulls), 1)
        self.assertEqual(pulls[0][-1], "pull")
        config = json.loads(executor.activated.read_bytes())
        self.assertEqual({s: model["image"] for s, model in config["services"].items()},
                         {**self.images, "db": SIDECAR})
        self.assertCountEqual(executor.label_inspected, [IMAGE, EXTRA, SIDECAR])
        self.assertFalse(any("@sha256:" in arg for call in executor.calls
                             if call[0][3:5] != ("image", "inspect") for arg in call[0]))

    def test_invalid_image_maps_fail_before_private_inputs_or_commands(self):
        cases = [{"web": IMAGE}, {**self.images, "extra": IMAGE},
                 {"web": IMAGE, "worker": "ghcr.io/example/image:latest"}, [], None]
        for images in cases:
            with self.subTest(images=images):
                executor = RecreateExecutor()
                with patch.object(pt, "_private_inputs", side_effect=AssertionError("private inputs read")):
                    with self.assertRaisesRegex(pt.PrebuiltTargetError, "^recreate_images_invalid$"):
                        self.recreate(executor, released_images=images)
                self.assertEqual(executor.calls, [])

    def test_fresh_runtime_input_is_rendered_each_time(self):
        runtime = Path(self.target.runtime_env_path)
        first = RecreateExecutor()
        self.recreate(first)
        runtime.write_text("synthetic=new-value\n", encoding="utf-8")
        second = RecreateExecutor()
        self.recreate(second)
        self.assertNotEqual(first.rendered_inputs, second.rendered_inputs)
        self.assertEqual(second.rendered_inputs, ["synthetic=new-value\n"])
        model = json.loads(second.activated.read_bytes())
        self.assertEqual(model["services"]["web"]["environment"]["DELIVERED"], "synthetic=new-value\n")

    def test_one_shot_keeps_the_configuration_label_of_its_own_deployment(self):
        executor = RecreateExecutor()
        inspect = executor.inspect
        executor.inspect = lambda s: (
            (*inspect(s), str(self.target.application_dir), "/earlier/deployed-config.json")
            if s == "worker" else inspect(s))
        result = self.recreate(executor)
        self.assertEqual(result.services, ("db", "web", "worker"))

    def test_older_configurations_stay_only_while_one_shot_containers_reference_them(self):
        with patch.object(pt, "_discard_older_configurations") as discard:
            self.recreate(RecreateExecutor())
            discard.assert_not_called()
        plain = replace(self.target, additional_image_services=(), one_shot_services=())
        executor = RecreateExecutor()
        executor.inspect = lambda s: {"web": (IMAGE, "running", False, "healthy", "sample", "web"),
                                      "db": (SIDECAR, "running", False, "healthy", "sample", "db")}[s]
        executor.ps = [row for row in executor.ps if row["Service"] != "worker"]
        del executor.config["services"]["worker"]
        with patch.object(pt, "_discard_older_configurations") as discard:
            self.recreate(executor, target=plain, released_images={"web": IMAGE})
            discard.assert_called_once()

    def test_an_unobserved_project_container_is_rejected(self):
        executor = RecreateExecutor(extra_project_ids=("e" * 64,))
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "^container_inventory_mismatch$"):
            self.recreate(executor)

    def test_one_shot_safeguards_still_apply(self):
        restarting = RecreateExecutor()
        restarting.config["services"]["worker"]["restart"] = "always"
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "^one_shot_restart_invalid$"):
            self.recreate(restarting)
        failed = RecreateExecutor()
        failed.ps[1]["ExitCode"] = 1
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "^one_shot_failed_worker$"):
            self.recreate(failed)

    def test_wrong_container_identity_or_configuration_is_rejected(self):
        for label, change, code in (
                ("image", lambda v: (EXTRA, *v[1:]), "container_identity_mismatch"),
                ("project", lambda v: (*v[:4], "other", *v[5:]), "container_identity_mismatch"),
                ("service", lambda v: (*v[:5], "other", *v[6:]), "container_identity_mismatch"),
                ("configuration", lambda v: (*v[:7], "/earlier/deployed-config.json"), "container_configuration_mismatch")):
            with self.subTest(label):
                executor = RecreateExecutor()
                inspect = executor.inspect
                executor.inspect = lambda s, inspect=inspect, change=change: (
                    change(inspect(s)) if s == "web" else inspect(s))
                if label == "configuration":
                    executor.inspect = lambda s, inspect=inspect: (
                        (*inspect(s), str(self.target.application_dir), "/earlier/deployed-config.json")
                        if s == "web" else inspect(s))
                with self.assertRaisesRegex(pt.PrebuiltTargetError, "^" + code + "$"):
                    self.recreate(executor)

    @skipIf(os.name == "nt", "configuration locking is POSIX-only")
    def test_deploy_cannot_overlap_recreate(self):
        seen = []
        def during_up(argv):
            if "up" in argv and not seen:
                seen.append(True)
                parallel = existing.FakeExecutor()
                with self.assertRaisesRegex(pt.PrebuiltTargetError, "^configuration_lock_unavailable$"):
                    self.execute(executor=parallel, target=self.deploy_target)
                self.assertEqual(parallel.calls, [])
        self.recreate(RecreateExecutor(hook=during_up))
        self.assertEqual(seen, [True])

    def test_blocked_gate_refuses_before_pull(self):
        self.write_gate("blocked")
        executor = RecreateExecutor()
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "^startup_gate_blocked$"):
            self.recreate(executor)
        self.assertFalse(any("pull" in call[0] for call in executor.calls))

    def test_health_wait_timeout_and_unhealthy(self):
        waiting = RecreateExecutor()
        waiting.ps[0]["Health"] = "starting"
        with patch.object(pt, "HEALTH_WAIT_SECONDS", 0):
            with self.assertRaisesRegex(pt.PrebuiltTargetError, "^health_wait_timeout$"):
                self.recreate(waiting)
        unhealthy = RecreateExecutor()
        unhealthy.inspect = lambda s: (
            {"web": IMAGE, "worker": EXTRA, "db": SIDECAR}[s],
            "exited" if s == "worker" else "running", False,
            "unhealthy" if s == "web" else None, "sample", s)
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "^container_unhealthy$"):
            self.recreate(unhealthy)

    def test_recovery_success_and_failure(self):
        self.write_gate("blocked")
        events = []
        recovery = existing.RecoveryHookTests.Recovery(events)
        self.recreate(RecreateExecutor(), recovery=recovery)
        self.assertEqual(events[0:2], ["admit", "before_activate"])
        self.assertEqual(events[2][0], "verified")
        events.clear()
        failing = RecreateExecutor(fail_at=lambda argv: "up" in argv)
        with self.assertRaisesRegex(pt.PrebuiltTargetError, "^command_failed$"):
            self.recreate(failing, recovery=recovery)
        self.assertEqual(events, ["admit", "before_activate", "failed"])

    def test_deploy_test_module_importable(self):
        self.assertTrue(callable(existing.PrebuiltTargetTests))
