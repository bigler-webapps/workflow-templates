from pathlib import Path

import yaml

ROLE = Path(__file__).resolve().parents[1]


def _tasks():
    def flatten(tasks):
        for task in tasks:
            yield task
            yield from flatten(task.get("block", []))
    return list(flatten(yaml.safe_load((ROLE / "tasks/main.yml").read_text())))


def test_retirement_sequence_and_default_mode():
    tasks = _tasks()
    names = [task["name"] for task in tasks]
    by_name = {task["name"]: task for task in tasks}
    assert yaml.safe_load((ROLE / "defaults/main.yml").read_text())["tailscale_default_daemon_retired"] is False
    sequence = ["Start the default Tailscale daemon for retirement", "Wait for the default Tailscale daemon to respond", "Log out of the retired default Tailscale daemon", "Verify the retired default Tailscale daemon is logged out", "Stop, disable, and mask the retired default Tailscale daemon"]
    assert [names.index(name) for name in sequence] == sorted(names.index(name) for name in sequence)
    block = by_name["Retire the default Tailscale daemon"]
    assert "_tailscaled_default_enabled.stdout | trim != 'masked'" in block["when"]
    assert all(task.get("no_log") is True for task in block["block"][1:4])
    assert "_tailscale_retire_before" in by_name[sequence[2]]["failed_when"]
    assert "NeedsLogin" in by_name[sequence[3]]["failed_when"]
    assert by_name[sequence[4]]["ansible.builtin.systemd"] == {"name": "tailscaled.service", "state": "stopped", "enabled": False, "masked": True}
    assert all("tailscale up" not in str(task) for task in block["block"])
    assert names.index("Unmask the default Tailscale daemon") < names.index("Ensure tailscaled service started and enabled")
    unmask = by_name["Unmask the default Tailscale daemon"]
    assert unmask["ansible.builtin.systemd"] == {"name": "tailscaled.service", "masked": False}
    assert unmask["when"] == "not tailscale_default_daemon_retired | bool"
    for name in ("Ensure tailscaled service started and enabled", "Bring Tailscale up", "Apply declared Tailscale preferences"):
        assert "not tailscale_default_daemon_retired | bool" in by_name[name]["when"]
