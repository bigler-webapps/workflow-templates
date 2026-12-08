"""Inventory helpers for the composite actions, and the restic version floor check.

The actions that installed restic on a runner are retired (WM-INF-234); an action that installs
restic again must keep the version floor guard.
"""

import re
from pathlib import Path


ACTION_ROOT = Path(__file__).resolve().parents[1] / "actions"


def steps(text):
    return re.split(r"(?=^    - name:)", text.split("\nruns:", 1)[1], flags=re.M)[1:]


def run_block(step):
    body = step.split("      run: |\n", 1)[1]
    lines = []
    for line in body.splitlines():
        if line.strip() and not line.startswith("        "):
            break
        lines.append(line[8:] if line.startswith("        ") else line)
    return "\n".join(lines).strip()


def actions():
    return {path.parent.name: steps(path.read_text(encoding="utf-8"))
            for path in ACTION_ROOT.glob("*/action.yml")}


def test_an_action_that_installs_restic_keeps_the_version_floor_guard():
    install = re.compile(r"\bapt(?:-get)?\s+install\b[^\n]*\brestic\b")
    all_actions = actions()
    assert all_actions  # Avoid a vacuous pass if the inventory breaks.
    for name, entries in all_actions.items():
        if any(install.search(step) for step in entries):
            assert any("Check restic version floor" in step for step in entries), name
