from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = (ROOT / ".github/workflows/app-ci.yml").read_text(encoding="utf-8")
PUBLISH_ACTION = (ROOT / ".github/actions/publish-backend-image/action.yml").read_text(encoding="utf-8")


class PublishBackendImageTests(unittest.TestCase):
    def _assert_no_direct_publish(self, workflow):
        self.assertNotIn("publish-backend-image", workflow)
        self.assertNotIn("publish_backend_image", workflow)
        self.assertNotIn("docker push", workflow)

    def test_publish_action_uses_the_run_token_and_preserves_the_empty_tag_guard(self):
        """The publish workflow relies on the run token, never a stored PAT."""
        self.assertIn("printf '%s' \"$GITHUB_TOKEN\" | docker login ghcr.io", PUBLISH_ACTION)
        self.assertIn('[ -n "$IMAGE_TAG" ] || { echo "❌ IMAGE_TAG is empty; refusing to publish.";', PUBLISH_ACTION)
        self.assertNotIn("GHCR_TOKEN", CI_WORKFLOW)
        self.assertNotIn("GHCR_TOKEN", PUBLISH_ACTION)

    def test_published_images_have_an_oci_source_label(self):
        """The normal build, the CI-6 full-image rebuild and the E2E full image are linked to the repo."""
        source_label = "--label org.opencontainers.image.source=https://github.com/${{ github.repository }}"
        self.assertEqual(CI_WORKFLOW.count(source_label), 3)
        self.assertEqual(PUBLISH_ACTION.count(source_label), 1)

    def test_image_tags_come_from_checkout_head_never_the_triggering_ref(self):
        """Each app's own main.yml resolves its own SHA (untested here); what
        this repo owns is that the publish action never falls
        back to `github.sha` (wrong on a merge-commit trigger) if a caller's
        resolution step is ever missing or misordered."""
        self.assertNotIn("github.sha", CI_WORKFLOW)
        self.assertNotIn("github.sha", PUBLISH_ACTION)
        self.assertIn('docker push "$PUBLISHED_IMAGE:$IMAGE_TAG"', PUBLISH_ACTION)
        self.assertNotIn('docker push "$PUBLISHED_IMAGE:latest"', PUBLISH_ACTION)

    def test_app_ci_yml_never_grows_its_own_direct_publish(self):
        """WFT-CI-25: app-ci.yml stopped calling the shared composite at all
        (CI-11 moved the real publish to each app's main.yml) -- it must not
        quietly regain one, composite-wrapped or a raw `docker push` of any
        form (reviewer-caught: the first version of this test only matched
        the one exact removed string, so a differently-worded reintroduced
        push -- e.g. `docker push ghcr.io/...:${GITHUB_SHA}` -- would have
        passed unnoticed)."""
        self._assert_no_direct_publish(CI_WORKFLOW)
        self.assertIn("outputs:\n  image:", PUBLISH_ACTION)
        self.assertIn('printf \'image=%s:%s\\n\' "$PUBLISHED_IMAGE" "$IMAGE_TAG" >> "$GITHUB_OUTPUT"', PUBLISH_ACTION)

    def test_assertion_fails_on_any_reintroduced_docker_push(self):
        """Mutation check (reviewer-caught): prove the broadened guard above
        actually catches a push shaped differently from the exact original
        string, not just a verbatim copy of it."""
        mutated = CI_WORKFLOW + '\n      - run: docker push ghcr.io/bigler-webapps/example-backend:${{ github.sha }}\n'
        with self.assertRaises(AssertionError):
            self._assert_no_direct_publish(mutated)

    def test_publish_uses_a_temporary_docker_config_before_docker_commands(self):
        """Runner-side build, login, and push cannot read or write the shared store."""
        config_export = 'export DOCKER_CONFIG="$DOCKER_CONFIG_DIR"'
        cleanup = 'trap \'rm -rf "$DOCKER_CONFIG_DIR"\' EXIT'
        self.assertIn('DOCKER_CONFIG_DIR="$(mktemp -d)"', PUBLISH_ACTION)
        self.assertIn(config_export, PUBLISH_ACTION)
        self.assertIn(cleanup, PUBLISH_ACTION)
        self.assertLess(PUBLISH_ACTION.index(config_export), PUBLISH_ACTION.index('docker build'))
        self.assertLess(PUBLISH_ACTION.index(config_export), PUBLISH_ACTION.index('docker login'))
