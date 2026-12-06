from pathlib import Path
import re

import yaml
from jinja2 import Environment

ROLE = Path(__file__).resolve().parents[1]


def _tasks():
    return yaml.safe_load((ROLE / "tasks/sudo.yml").read_text())


def test_ci_profile_includes_the_sudo_policy_file():
    ci = yaml.safe_load((ROLE / "tasks/ci.yml").read_text())
    assert any(task.get("ansible.builtin.include_tasks") == "sudo.yml" for task in ci)
    assert not any(task.get("name") == "Grant gh-runner passwordless sudo" for task in ci)


def _env():
    env = Environment(trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
    env.filters["bool"] = bool
    env.tests["search"] = lambda value, pattern: re.search(pattern, value) is not None
    return env


def test_narrowed_sudoers_default_and_allowlist_are_exact_and_safe():
    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
    assert defaults["github_runner_sudo_narrowed"] is False
    assert defaults["github_runner_sudo_commands"] == []
    commands = ["/usr/bin/apt-get update -qq", "/usr/bin/apt-get install -y --no-install-recommends restic jq"]
    task = next(task for task in _tasks() if task["name"] == "Grant gh-runner passwordless sudo")
    content = task["ansible.builtin.copy"]["content"]
    context = dict(github_runner_user="gh-runner", github_runner_sudo_commands=commands)
    assert _env().from_string(content).render(**context, github_runner_sudo_narrowed=False) == "gh-runner ALL=(ALL) NOPASSWD:ALL\n"
    assert _env().from_string(content).render(**context, github_runner_sudo_narrowed=True) == "gh-runner ALL=(ALL) NOPASSWD:" + ", ".join(commands) + "\n"
    assert task["ansible.builtin.copy"]["validate"] == "visudo -cf %s"


def test_narrowed_empty_allowlist_removes_file_without_rendering():
    tasks = {task["name"]: task for task in _tasks()}
    grant = tasks["Grant gh-runner passwordless sudo"]
    remove = tasks["Remove gh-runner sudo entirely when narrowed with an empty allowlist"]
    context = dict(github_runner_sudo_narrowed=True, github_runner_sudo_commands=[])
    assert not _env().compile_expression(grant["when"])(**context)
    assert _env().compile_expression(remove["when"])(**context)
    assert remove["ansible.builtin.file"] == {"path": "/etc/sudoers.d/90-{{ github_runner_user }}", "state": "absent"}


def test_narrowed_sudo_assertion_executes_against_unsafe_entries():
    task = next(task for task in _tasks() if task["name"] == "Assert narrowed gh-runner sudo commands are safe")
    conditions = [_env().compile_expression(condition) for condition in task["ansible.builtin.assert"]["that"]]
    def passes(commands):
        return all(condition(github_runner_sudo_commands=commands) for condition in conditions)
    for unsafe in ("/usr/bin/php", "/usr/bin/awk", "/usr/bin/systemctl", "/usr/bin/apt-get install foo;bar", "/bin/bash","/usr/bin/python3", "/usr/bin/tailscale", "ALL", "/usr/bin/apt-get *", "/usr/bin/apt-get ?", "/usr/bin/apt-get [ab]", "/usr/bin/apt-get,foo", r"/usr/bin/apt-get \foo"):
        assert not passes([unsafe]), unsafe
    assert passes([])
    assert passes(["/usr/bin/apt-get update -qq", "/usr/bin/apt-get install -y --no-install-recommends restic", "/usr/bin/apt-get install -y --no-install-recommends restic jq"])
    assert task["when"] == "github_runner_sudo_narrowed | bool"


def test_retired_mode_has_no_runner_socket_operator_grant_task():
    ci = yaml.safe_load((ROLE / "tasks/ci.yml").read_text())
    for task in _tasks() + ci:
        assert "operator" not in str(task).lower(), task.get("name")
