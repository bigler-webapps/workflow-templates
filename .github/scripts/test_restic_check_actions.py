"""Tests for the restic-check-local composite action (INF-23).

The B2 check moved to an ops timer and its composite action is retired (WM-INF-234); only the
local-repository check remains here. Structural checks read the raw YAML text.

Run: python .github/scripts/test_restic_check_actions.py
"""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
LOCAL_ACTION = (ROOT / ".github/actions/restic-check-local/action.yml").read_text(encoding="utf-8")


class ResticCheckStructuralTests(unittest.TestCase):
    def test_action_never_mutates_the_repository(self):
        # Scoped to the actual steps (`runs:` onward) -- the description
        # block legitimately documents these commands in prose as things the
        # action must NOT do.
        steps_only = LOCAL_ACTION.split("\nruns:", 1)[1]
        for forbidden in ("restic repair", "restic prune", "restic forget", "restic unlock"):
            self.assertNotIn(forbidden, steps_only, f"local action must never run '{forbidden}'")

    def test_local_action_reads_all_data_every_run(self):
        self.assertIn("restic check --read-data\n", LOCAL_ACTION)
        self.assertNotIn("read-data-subset", LOCAL_ACTION)

    def test_local_action_targets_the_local_repo_path_not_b2(self):
        self.assertIn("restic_repo_local", LOCAL_ACTION)
        self.assertNotIn("b2_key_id", LOCAL_ACTION)
        self.assertNotIn("AWS_ACCESS_KEY_ID", LOCAL_ACTION)

    def test_the_b2_check_action_is_retired(self):
        self.assertFalse((ROOT / ".github/actions/restic-check-b2").exists())


if __name__ == "__main__":
    unittest.main()
