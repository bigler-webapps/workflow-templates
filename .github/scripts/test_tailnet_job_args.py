from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_runner_args_file_is_optional_and_supplied_to_both_tailnet_connect_joins():
    action = yaml.safe_load((ROOT / ".github/actions/tailnet-connect/action.yml").read_text(encoding="utf-8"))
    steps = action["runs"]["steps"]
    read = next(i for i, step in enumerate(steps) if step.get("id") == "ts_args")
    joins = [step for step in steps if str(step.get("uses", "")).startswith("tailscale/github-action")]
    assert read == 0
    assert "if [ -f /etc/tailnet-runner/job-up-args ]" in steps[read]["run"]
    assert len(joins) == 2
    assert all(step["with"]["args"] == "${{ steps.ts_args.outputs.args }}" for step in joins)


def test_tailnet_tag_is_required_without_a_default():
    action = yaml.safe_load((ROOT / ".github/actions/tailnet-connect/action.yml").read_text(encoding="utf-8"))
    tag = action["inputs"]["ts_tag"]
    assert tag["required"] is True
    assert "default" not in tag


def test_retired_nested_tailnet_calls_stay_absent():
    for path in (ROOT / ".github/actions").glob("*/action.yml"):
        text = path.read_text(encoding="utf-8")
        assert "tailnet-connect@v2.15.0" not in text
        assert "tailnet-connect@v2.5.2" not in text
