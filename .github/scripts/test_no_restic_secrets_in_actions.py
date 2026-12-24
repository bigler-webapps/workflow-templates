"""No workflow or composite action reads restic or B2 credentials, and retired ones stay absent.

The restic and B2 consumers run on ops, not in GitHub (WM-INF-234 requirement 5).

Run: python -I -B .github/scripts/test_no_restic_secrets_in_actions.py
"""

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
GITHUB = ROOT / ".github"
# A full name, so a prefix filter such as deploy-app's `^(SSH_|B2_|RESTIC_...)` env scrub is not a credential read.
NAMES = re.compile(r"\b(?:RESTIC_|B2_)\w+", re.IGNORECASE)


def credential_names(text):
    return frozenset(match.group(0).lower() for match in NAMES.finditer(text))


def violations(files):
    """files: relative posix path -> text. Returns one problem per file that names a credential."""
    return [
        f"{relative}: names {sorted(credential_names(text))}"
        for relative, text in sorted(files.items())
        if credential_names(text)
    ]


def tree_files():
    files = {}
    for folder in ("actions", "workflows"):
        for path in sorted((GITHUB / folder).rglob("*")):
            if path.is_file() and path.suffix in (".yml", ".yaml"):
                files[path.relative_to(ROOT).as_posix()] = path.read_text(encoding="utf-8")
    return files


class NoResticSecretsTests(unittest.TestCase):
    def test_the_tree_names_no_restic_or_b2_credential(self):
        files = tree_files()
        # The inventory must cover both folders.
        self.assertTrue(any(name.startswith(".github/workflows/") for name in files))
        self.assertTrue(any(name.startswith(".github/actions/") for name in files))
        self.assertEqual(violations(files), [])

    def test_a_synthetic_action_naming_credentials_fails(self):
        tree = tree_files()
        tree[".github/actions/synthetic/action.yml"] = (
            "runs:\n  using: composite\n  steps:\n    - run: x\n"
            "      env:\n        RESTIC_REPO_B2: ${{ inputs.repo }}\n        K: ${{ inputs.b2_key_id }}\n"
        )
        problems = violations(tree)
        self.assertEqual(len(problems), 1)
        self.assertIn("synthetic", problems[0])

    def test_a_synthetic_workflow_with_a_b2_secret_fails(self):
        tree = tree_files()
        tree[".github/workflows/synthetic.yml"] = "jobs:\n  j:\n    env:\n      B2_KEY_ID: ${{ secrets.B2_KEY_ID }}\n"
        self.assertTrue(any("synthetic.yml" in problem for problem in violations(tree)))

    def test_the_retired_composites_and_workflow_are_absent(self):
        for action in (
            "restore", "restore-source-export", "restore-dest-import", "restic-init", "restic-check-b2",
            "janitor", "deploy-traefik", "sync-kuma-notifications", "restic-check-local", "backup",
        ):
            self.assertFalse((GITHUB / "actions" / action).exists(), action)
        self.assertFalse((GITHUB / "workflows" / "restore-cross-server.yml").exists())


if __name__ == "__main__":
    unittest.main()
