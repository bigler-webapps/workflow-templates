"""No workflow or composite action reads restic or B2 credentials, except two pinned exceptions.

The restic and B2 consumers run on ops, not in GitHub (WM-INF-234 requirement 5). The exceptions are
the `backup` and `restic-check-local` composite actions, owned by WM-INF-227 and WM-SEC-42 and
recorded on 2026-12-08. Each exception pins the exact names its file uses today: a new name in an
excepted file fails, and so does a pinned name that is gone, so the owner shrinks the entry as the
action is migrated and deletes it when the action is retired.

Run: python -I -B .github/scripts/test_no_restic_secrets_in_actions.py
"""

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
GITHUB = ROOT / ".github"
# A full name, so a prefix filter such as deploy-app's `^(SSH_|B2_|RESTIC_...)` env scrub is not a credential read.
NAMES = re.compile(r"\b(?:RESTIC_|B2_)\w+", re.IGNORECASE)

# Owner WM-INF-227 / WM-SEC-42, recorded 2026-12-08. Names are compared in lower case.
EXCEPTIONS = {
    ".github/actions/backup/action.yml": frozenset({
        "b2_app_key", "b2_key_id", "b2_snapshot_created", "restic_password", "restic_repository",
        "restic_repo_b2", "restic_repo_local", "restic_v2",
    }),
    ".github/actions/restic-check-local/action.yml": frozenset({
        "restic_password", "restic_repository", "restic_repo_local", "restic_v2",
    }),
}


def credential_names(text):
    return frozenset(match.group(0).lower() for match in NAMES.finditer(text))


def violations(files):
    """files: relative posix path -> text. Returns a list of problems against EXCEPTIONS."""
    problems = []
    for relative, text in sorted(files.items()):
        names = credential_names(text)
        if relative not in EXCEPTIONS:
            if names:
                problems.append(f"{relative}: names {sorted(names)} outside the exceptions")
            continue
        extra = names - EXCEPTIONS[relative]
        if extra:
            problems.append(f"{relative}: new credential names {sorted(extra)}")
    for relative, pinned in EXCEPTIONS.items():
        if relative not in files:
            problems.append(f"{relative}: gone, delete its exception")
        elif pinned - credential_names(files[relative]):
            problems.append(f"{relative}: pinned names no longer used {sorted(pinned - credential_names(files[relative]))}, shrink its exception")
    return problems


def tree_files():
    files = {}
    for folder in ("actions", "workflows"):
        for path in sorted((GITHUB / folder).rglob("*")):
            if path.is_file() and path.suffix in (".yml", ".yaml"):
                files[path.relative_to(ROOT).as_posix()] = path.read_text(encoding="utf-8")
    return files


class NoResticSecretsTests(unittest.TestCase):
    def test_the_tree_has_only_the_pinned_exceptions(self):
        files = tree_files()
        # The inventory must cover both folders and every pinned exception.
        self.assertTrue(any(name.startswith(".github/workflows/") for name in files))
        self.assertTrue(any(name.startswith(".github/actions/") for name in files))
        self.assertLessEqual(set(EXCEPTIONS), set(files))
        self.assertEqual(violations(files), [])

    def test_a_synthetic_action_outside_the_exceptions_fails(self):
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

    def test_a_new_name_in_an_excepted_action_fails(self):
        tree = tree_files()
        key = ".github/actions/restic-check-local/action.yml"
        tree[key] += "\n# env: B2_NEW_SECRET\n"
        self.assertTrue(any("b2_new_secret" in problem for problem in violations(tree)))

    def test_a_retired_exception_must_be_deleted(self):
        tree = tree_files()
        del tree[".github/actions/backup/action.yml"]
        self.assertTrue(any("gone" in problem for problem in violations(tree)))
        tree = tree_files()
        tree[".github/actions/backup/action.yml"] = "runs:\n  using: composite\n"
        self.assertTrue(any("no longer used" in problem for problem in violations(tree)))

    def test_the_retired_restic_and_restore_composites_are_absent(self):
        for action in ("restore", "restore-source-export", "restore-dest-import", "restic-init", "restic-check-b2"):
            self.assertFalse((GITHUB / "actions" / action).exists(), action)
        self.assertFalse((GITHUB / "workflows" / "restore-cross-server.yml").exists())


if __name__ == "__main__":
    unittest.main()
