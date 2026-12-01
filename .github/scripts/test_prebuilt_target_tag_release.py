"""Production tag identity policy for the image target."""

from dataclasses import replace
from unittest.mock import patch

from test_prebuilt_target import IDENTITY, NAMESPACE, FakeExecutor, TargetFixture, pt, registry_read, rm


HPC = "bigler-webapps/hpc-bridge"


class TagReleaseTests(TargetFixture):
    def test_production_hpc_tag_passes_validation_and_deploy_check(self):
        identity = replace(IDENTITY, repository=HPC, ref="refs/tags/v0.20.1")
        target = replace(self.target, environment="production")
        pt._validate_target(target, identity)
        raw = rm.produce_image_manifest(
            identity, expected_namespace=NAMESPACE, pushed_tag=rm.release_image_tag(identity),
            resolve_pushed_image=registry_read,
        )
        # Stop immediately after the second ref check, without invoking Docker.
        with patch.object(pt, "_release_ref_allowed", wraps=pt._release_ref_allowed) as allowed, \
             patch.object(pt, "_lock_configurations", side_effect=pt.PrebuiltTargetError("reached_lock")):
            with self.assertRaises(pt.PrebuiltTargetError) as raised:
                self.execute(raw_manifest=raw, expected_identity=identity, target=target,
                             executor=FakeExecutor())
        self.assertEqual(raised.exception.code, "reached_lock")
        self.assertEqual(allowed.call_count, 2)

    def test_refusals(self):
        cases = [
            ("production", IDENTITY.repository, "refs/tags/v0.20.1"),
            ("staging", HPC, "refs/tags/v0.20.1"),
            ("production", HPC, "refs/heads/develop"),
            *(("production", HPC, ref) for ref in (
                "refs/tags/v1.2", "refs/tags/v01.2.3", "refs/tags/v1.2.3-rc1",
                "refs/tags/V1.2.3", "refs/tags/v1.2.3/x")),
        ]
        for environment, repository, ref in cases:
            with self.subTest(environment=environment, repository=repository, ref=ref):
                identity = replace(IDENTITY, repository=repository, ref=ref)
                # Exercise this boundary even for identities rejected earlier by manifest validation.
                with patch.object(rm, "_validate_identity"):
                    with self.assertRaises(pt.PrebuiltTargetError) as raised:
                        pt._validate_target(replace(self.target, environment=environment), identity)
                self.assertEqual(raised.exception.code, "environment_ref_mismatch")

    def test_production_main_remains_allowed(self):
        for repository in (HPC, IDENTITY.repository):
            with self.subTest(repository=repository):
                identity = replace(IDENTITY, repository=repository, ref="refs/heads/main")
                pt._validate_target(replace(self.target, environment="production"), identity)

    def test_production_hpc_tag_is_accepted_by_format_not_by_value(self):
        for tag in ("v0.0.0", "v0.20.0", "v1.0.0", "v10.20.30", "v0.20.1"):
            with self.subTest(tag=tag):
                identity = replace(IDENTITY, repository=HPC, ref="refs/tags/" + tag)
                pt._validate_target(replace(self.target, environment="production"), identity)
                self.assertTrue(pt._release_ref_allowed("production", HPC, identity.ref))

    def test_non_string_ref_is_refused(self):
        self.assertFalse(pt._release_ref_allowed("production", HPC, None))
