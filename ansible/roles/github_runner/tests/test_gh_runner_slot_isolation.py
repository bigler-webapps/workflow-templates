"""Offline policy, service rendering and registration tests for CI runner slots."""

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from jinja2 import Environment, StrictUndefined
from jinja2.nativetypes import NativeEnvironment


ROLE = Path(__file__).resolve().parents[1]
DEFAULTS = yaml.safe_load((ROLE / "defaults/main.yml").read_text(encoding="utf-8"))
ENV = NativeEnvironment(undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
ENV.tests["match"] = lambda value, pattern: re.match(pattern, value) is not None
ENV.filters.update(split=lambda value, separator: value.split(separator), combine=lambda a, b: a | b,
                   to_json=json.dumps, bool=bool,
                   unique=lambda values: list(dict.fromkeys(values)),  # Ansible's unique returns a list, Jinja's a generator
                   dict2items=lambda mapping: [{"key": key, "value": value} for key, value in mapping.items()])
CI_KEY = "a" * 32
RELEASE_KEY = "b" * 32


def tasks(filename):
    return {task["name"]: task for task in yaml.safe_load((ROLE / "tasks" / filename).read_text(encoding="utf-8"))}


def render(source, **context):
    return ENV.from_string(source).render(**context)


def template(name, **context):
    return render((ROLE / "templates" / name).read_text(encoding="utf-8"), **context)


def evaluate(condition, **context):
    return ENV.compile_expression(condition)(**context)


def enabled(task, **context):
    conditions = task.get("when", [])
    if isinstance(conditions, str):
        conditions = [conditions]
    return all(evaluate(condition, **context) for condition in conditions)


def context(**overrides):
    values = DEFAULTS | {
        "github_runner_app_id": "1", "github_runner_app_installation_id": "2",
        "github_runner_issuer_host": "127.0.0.1", "github_runner_issuer_caller": "ci-caller",
        "github_runner_release_issuer_caller": "release-caller", "github_runner_issuer_key": CI_KEY,
        "github_runner_release_issuer_key": RELEASE_KEY, "_github_runner_active_slots": [1, 2, 3, 4, 5],
        "ansible_check_mode": False,
    } | overrides
    values["github_runner_labels"] = render(values["github_runner_labels"], **values)
    return values


def test_default_templates_match_previous_renders_byte_for_byte():
    assert DEFAULTS["github_runner_slot_isolation"] is False
    assert DEFAULTS["github_runner_slot_isolation_purge_data"] is False
    assert DEFAULTS["github_runner_release_slot"] == 0
    assert DEFAULTS["github_runner_release_issuer_caller"] == ""
    assert DEFAULTS["github_runner_release_issuer_key"] == ""
    assert context()["github_runner_labels"] == "self-hosted,netcup"

    # Rendered from the previous templates using the same Ansible whitespace settings.
    golden = {
        "gh-runner@.service.j2": "2ef77ca2740cde34d8a8a4f54220e3de46571b840529656a05c3b783094c7971",
        "ci-issue-jit.py.j2": "36cbc4b723bb8c71ca7fdf0ee299f4db2854276573b08935a475fd6b6d2b0a6d",
        "jit-config-issuer.sh.j2": "a80c9ca224f8cf9ee2c6b39e454be99808c14a16781e1e1aa1ef7e7a3c7e23c2",
        "jit-config.sh.j2": "876b2f85290e8ef0903ab0c72a81cccb65db2a4c01dd09bc530a6a1c5f5bd1f3",
    }
    for name, digest in golden.items():
        assert hashlib.sha256(template(name, **context()).encode()).hexdigest() == digest, name


def test_each_slot_has_its_own_user_manager_and_docker_paths():
    values = context(github_runner_slot_isolation=True, github_runner_release_slot=5)
    runner = template("gh-runner@.service.j2", **values)
    identities = tasks("slot-users.yml")
    group = identities["Create a dedicated primary group per slot"]["ansible.builtin.group"]
    user = identities["Create a dedicated slot system account without supplemental groups"]["ansible.builtin.user"]
    assert user["system"] and user["password_lock"]
    assert user["groups"] == "" and user["append"] is False
    assert user["shell"] == "/usr/sbin/nologin"
    assert runner.count("PrivateTmp=true") == 1
    # PID 1 must stay readable: the Actions runner opens /proc/1/cgroup to create a job container network.
    assert "ProtectProc=default" in runner and "ProtectProc=invisible" not in runner
    assert "NoNewPrivileges=true" in runner
    # Checkout files must stay world-readable inside the private work dir (0600 broke COPY-without-chown image reads).
    assert "UMask=0022\n" in runner and "UMask=0077" not in runner
    assert "--jitconfig" not in runner and "ACTIONS_RUNNER_INPUT_JITCONFIG" in runner

    config = identities["Point each runner at its own runtime socket"]["ansible.builtin.copy"]
    daemon = (ROLE / "files/gh-runner-docker.service").read_text(encoding="utf-8")
    start = tasks("slot-docker.yml")["Start and enable Docker in the slot user manager"]
    assert start["ansible.builtin.systemd"]["scope"] == "user"
    assert start["ansible.builtin.systemd"]["enabled"]
    sockets = set()
    data_roots = set()
    passwd = {f"gh-runner-slot{slot}": ["x", str(900 + slot)] for slot in range(1, 6)}
    for slot in range(1, 6):
        name = f"gh-runner-slot{slot}"
        uid = passwd[name][1]
        name_context = dict(item=slot, ansible_facts={"getent_passwd": passwd})
        unit = runner.replace("%i", str(slot))
        for field in (group["name"], user["name"], user["group"]):
            assert render(field, **name_context) == name
        assert f"User={name}\nGroup={name}\n" in unit
        assert f"EnvironmentFile={render(config['dest'], **name_context)}\n" in unit
        home = render(user["home"], **name_context)
        docker = daemon.replace("%t", f"/run/user/{uid}").replace("%h", home)
        sockets.add(re.search(r"--host=(\S+)", docker)[1])
        data_roots.add(re.search(r"--data-root=(\S+)", docker)[1])
        assert f"DOCKER_HOST=unix:///run/user/{uid}/docker.sock" in render(config["content"], **name_context)
        assert render(start["become_user"], _slot_account=name) == name
    assert sockets == {f"unix:///run/user/{uid}/docker.sock" for uid in range(901, 906)}
    assert data_roots == {f"/var/lib/gh-runner-slots/gh-runner-slot{slot}/docker" for slot in range(1, 6)}


def test_shared_files_and_runner_distribution_are_protected():
    values = context(github_runner_slot_isolation=True)
    ci = tasks("ci.yml")
    transition = tasks("slot-transition.yml")
    base = transition["Create the immutable isolated runner base"]["ansible.builtin.file"]
    assert base["owner"] == base["group"] == "root" and base["mode"] == "0755"
    shared = {
        "Deploy issuer client configuration": "copy", "Deploy issuer client": "template",
        "Deploy JIT-config broker script": "template", "Deploy systemd template unit for gh-runner": "template",
        "Extract actions/runner to base runner directory": "unarchive", "Ensure base directories exist": "file",
    }
    for name, module in shared.items():
        attrs = ci[name][f"ansible.builtin.{module}"]
        assert render(attrs["owner"], **values) == render(attrs["group"], **values) == "root", name
        if "mode" in attrs:
            assert int(render(attrs["mode"], **values), 8) & 0o022 == 0, name
    installer = tasks("slot-runner.yml")["Install a new immutable runner copy without traversing the old job workspace"]
    slot_mode = next(task["ansible.builtin.file"] for task in installer["block"]
                     if task["name"] == "Allow slot writes while protecting root-owned directory entries")
    assert slot_mode["owner"] == "root" and slot_mode["mode"] == "1770"
    assert render(slot_mode["group"], _slot_number=5) == "gh-runner-slot5"


def test_a_new_slot_tree_revision_replaces_each_slot_tree_once_and_archives_the_old_workspace():
    # Checkouts in an existing workspace keep their old file modes, so the umask change (0077 -> 0022) is only
    # effective once the old tree (with its _work) has moved to the archive.
    assert DEFAULTS["github_runner_slot_tree_revision"] == 2
    values = context(github_runner_slot_isolation=True, _slot_number=3,
                     _github_runner_slot_stage={"path": "/opt/gh-runner-archive/slot-3-x"})
    version, base = values["github_runner_version"], values["github_runner_base_dir"]
    slot_tasks = tasks("slot-runner.yml")
    check = slot_tasks["Check the isolated slot's runner version"]
    marker = f"{base}/slot-3/.role-runner-{version}-r2"
    assert render(check["ansible.builtin.stat"]["path"], **values) == marker
    # The marker an earlier apply left behind (no revision) no longer counts as installed.
    assert render(check["ansible.builtin.stat"]["path"], **values) != f"{base}/slot-3/.role-runner-{version}"
    bumped = values | {"github_runner_slot_tree_revision": 3}
    assert render(check["ansible.builtin.stat"]["path"], **bumped) == f"{base}/slot-3/.role-runner-{version}-r3"
    installer = slot_tasks["Install a new immutable runner copy without traversing the old job workspace"]
    steps = {task["name"]: task for task in installer["block"]}
    written = steps["Mark the immutable copy with its installed version"]["ansible.builtin.copy"]
    assert render(written["dest"], **values) == f"/opt/gh-runner-archive/slot-3-x/.role-runner-{version}-r2"
    assert written["owner"] == written["group"] == "root"
    # An existing slot tree is moved whole (job workspace included) to the archive, never deleted in place.
    move = steps["Save the previous workspace by moving the entire slot directory"]["ansible.builtin.command"]["argv"]
    assert move[:3] == ["mv", "-T", "--"] and move[3].endswith("/slot-{{ _slot_number }}")
    assert "-previous" in move[4] and installer["become"] is True
    stopped = [name for name in steps if name.startswith("Stop the slot")]
    assert list(steps).index(stopped[0]) < list(steps).index("Save the previous workspace by moving the entire slot directory")


@pytest.mark.parametrize("isolation", [False, True])
def test_release_layout_requires_exact_slot_labels_and_rejects_extras(isolation):
    policy = tasks("slot-policy.yml")
    task = policy["Validate each slot against the issuer's release routing layout"]
    expected = {
        1: "netcup-ci,netcup,netcup-bulk,netcup-heavy-bulk", 2: "netcup-ci,netcup,netcup-bulk,netcup-heavy-bulk",
        3: "netcup-ci,netcup,netcup-heavy", 4: "netcup-ci,netcup,netcup-heavy", 5: "netcup-deploy",
    }
    values = context(github_runner_slot_isolation=isolation, github_runner_release_slot=5, github_runner_slots=5,
                     github_runner_labels="self-hosted")
    assert values["github_runner_labels"] == "self-hosted"
    assert values["_github_runner_issuer_slot_labels"] == expected
    assert enabled(task, **values)

    def accepts(labels):
        inputs = values | {"github_runner_slot_extra_labels": labels}
        inputs["_slot_labels"] = render(task["vars"]["_slot_labels"], **inputs)
        return all(evaluate(expression, **inputs, item=slot)
                   for slot in render(task["loop"], **inputs) for expression in task["ansible.builtin.assert"]["that"])

    # Without a production slot the release slot takes the production label as well.
    merged = expected | {5: "netcup-deploy,netcup-production"}
    assert accepts({}) and accepts(merged)
    assert not accepts(expected)
    values = values | {"github_runner_labels": "self-hosted,netcup"}
    assert not accepts({}) and not accepts(merged)
    values = values | {"github_runner_labels": "self-hosted"}
    assert not accepts(merged | {5: merged[5] + ",netcup"})
    assert not accepts(merged | {5: merged[5] + ",self-hosted"})
    assert not accepts(merged | {1: merged[1] + ",netcup-deploy"})
    assert not accepts(merged | {3: "netcup-ci,netcup;unsafe,netcup-heavy"})


@pytest.mark.parametrize("isolation", [True, False])
def test_issuer_selects_caller_and_key_by_slot_in_both_layouts(tmp_path, capsys, isolation):
    values = context(github_runner_slot_isolation=isolation, github_runner_release_slot=5,
                     github_runner_base_dir=tmp_path.as_posix())
    ci = tasks("ci.yml")
    config_args = ci["Deploy issuer client configuration"]["ansible.builtin.copy"]
    configuration = render(config_args["content"], **values)
    (tmp_path / "issuer.json").write_text(json.dumps(configuration) if isinstance(configuration, dict) else configuration,
                                         encoding="utf-8")
    key_args = ci["Deploy issuer caller key"]
    assert key_args["no_log"] is True and key_args["ansible.builtin.copy"]["mode"] == "0600"
    copy = key_args["ansible.builtin.copy"]
    for slot in render(key_args["loop"], **values):
        path = Path(render(copy["dest"], **values, item=slot))
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = render(copy["content"], **values, item=slot)
        path.write_text(json.dumps(payload) if isinstance(payload, dict) else payload, encoding="ascii")
        assert render(copy["owner"], **values, item=slot) == (f"gh-runner-slot{slot}" if isolation else "gh-runner")
        assert render(copy["group"], **values, item=slot) == render(copy["owner"], **values, item=slot)

    client = {}
    exec(template("ci-issue-jit.py.j2", **values), client)
    assert client["load"](1)[2:] == ("ci-caller", CI_KEY.encode())
    assert client["load"](5)[2:] == ("release-caller", RELEASE_KEY.encode())
    if isolation:
        key_parent = ci["Restrict signing-key paths to each slot's own group"]["ansible.builtin.file"]
        assert key_parent["owner"] == "root" and key_parent["mode"] == "0710"
        assert render(key_parent["group"], item=5) == "gh-runner-slot5"
        assert not (tmp_path / "issuer.key").exists()
        (tmp_path / "issuer-keys/5/key").unlink()
        with pytest.raises(SystemExit):
            client["load"](5)
        assert capsys.readouterr() == ("", "ci-issue-jit: config_unavailable\n")
    else:
        assert not (tmp_path / "issuer-keys").exists()
        assert (tmp_path / "issuer.key").is_file()


@pytest.mark.parametrize("name", ["Deploy issuer client configuration", "Deploy issuer caller key"])
def test_issuer_files_end_in_a_real_newline_not_an_escape_in_the_template_text(name):
    # Jinja decodes '\n' in an expression, so a render test cannot see the difference; Ansible's own templating
    # wrote the two characters backslash and n into issuer.json and the key files (netcup-runner-1, 2026-12-16).
    # The newline must be a YAML-decoded character of the task's content, never an expression inside it.
    raw = yaml.safe_load((ROLE / "tasks/ci.yml").read_text(encoding="utf-8"))
    content = next(task for task in raw if task["name"] == name)["ansible.builtin.copy"]["content"]
    assert isinstance(content, str) and content.endswith("}}\n")
    assert "\\" not in content and "'\n'" not in content
    plain = Environment(undefined=StrictUndefined, keep_trailing_newline=True)  # strings, not native types
    plain.filters.update(ENV.filters)
    for values in (context(github_runner_slot_isolation=True, github_runner_release_slot=5),
                   context(github_runner_slot_isolation=False, github_runner_release_slot=5)):
        for item in (0, 1, 5):
            text = plain.from_string(content).render(**values, item=item)
            assert text.endswith("\n") and text.count("\n") == 1 and "\\" not in text


def test_rollback_reenables_shared_user_and_retains_data_by_default():
    isolated = context(github_runner_slot_isolation=True, github_runner_release_slot=5)
    restored = isolated | {"github_runner_slot_isolation": False}
    ci = tasks("ci.yml")
    shared_group = ci["Add gh-runner user to docker group"]
    assert not enabled(shared_group, **isolated) and enabled(shared_group, **restored)
    assert shared_group["ansible.builtin.user"]["groups"] == ["docker"]
    assert not enabled(ci["Provision isolated slot users and their Docker services"], **restored)
    unit = template("gh-runner@.service.j2", **restored)
    assert "User=gh-runner\nGroup=gh-runner\n" in unit and "After=network-online.target docker.service" in unit
    assert "DOCKER_HOST" not in unit and "/etc/gh-runner-slots" not in unit
    transition = tasks("slot-transition.yml")
    expression = transition["Determine whether the runner filesystem layout is changing"]
    assert render(expression["ansible.builtin.set_fact"]["_github_runner_layout_changed"], **restored,
                  _github_runner_base={"stat": {"exists": True}},
                  _github_runner_isolated_marker={"stat": {"isreg": True, "uid": 0}}) is True
    quarantine = transition["Quarantine the previous runner tree before changing execution identity"]
    key_cleanup = next(task for task in quarantine["block"] if "issuer key" in task["name"])
    assert key_cleanup["ansible.builtin.file"]["state"] == "absent"
    retire = tasks("slot-retire.yml")
    assert retire["Stop the isolated account's user manager and Docker daemon"]["ansible.builtin.systemd"]["state"] == "stopped"
    purge = retire["Remove the slot home and image store on explicit rollback purge"]
    assert not enabled(purge, **restored)
    assert enabled(purge, **(restored | {"github_runner_slot_isolation_purge_data": True}))


# Keys with enough distinct characters to pass the strength rule (the byte-repeating CI_KEY/RELEASE_KEY above would not).
POLICY_CI_KEY = "ci-key-0123456789abcdef-uvwxyz-1"
POLICY_RELEASE_KEY = "release-key-0123456789abcdef-xyz"
RELEASE_LAYOUT = {"github_runner_slot_isolation": True, "github_runner_release_slot": 5, "github_runner_slots": 5,
                  "github_runner_jit_broker": "issuer", "github_runner_labels": "self-hosted",
                  "github_runner_issuer_key": POLICY_CI_KEY, "github_runner_release_issuer_key": POLICY_RELEASE_KEY}


def assertion_passes(filename, name, **overrides):
    """True when the task is skipped or every condition of its assert holds, as Ansible would decide."""
    task = tasks(filename)[name]
    values = context(**(RELEASE_LAYOUT | overrides))
    return not enabled(task, **values) or all(
        evaluate(expression, **values) for expression in task["ansible.builtin.assert"]["that"])


@pytest.mark.parametrize("override", [
    {"github_runner_release_slot": 4},
    {"github_runner_release_slot": "5"},
    {"github_runner_slot_isolation": "yes"},
    {"github_runner_slot_isolation_purge_data": "no"},
    {"github_runner_labels": "self-hosted,netcup-deploy"},
    {"github_runner_labels": "self-hosted,NetCup-Deploy"},
    {"github_runner_slot_extra_labels": {4: "netcup-deploy"}},
    {"github_runner_slot_extra_labels": {1: "netcup-ci,Netcup-Deploy"}},
])
def test_release_label_reservation_refuses_other_slots_and_spellings(override):
    name = "Validate the slot switches and release label reservation"
    assert assertion_passes("slot-policy.yml", name)
    assert assertion_passes("slot-policy.yml", name, github_runner_slot_extra_labels={5: "netcup-deploy"})
    assert not assertion_passes("slot-policy.yml", name, **override)


@pytest.mark.parametrize("override", [
    {"github_runner_base_dir": "/srv/gh-runner"},
    {"github_runner_user": "root"},
    {"github_runner_user": "gh-runner-slot3"},
    {"github_runner_jit_broker": "local"},
    {"github_runner_slots": 6},
    {"github_runner_slots": 0},
    {"github_runner_slots": 4},
    {"github_runner_slots": 5, "github_runner_retired_slots": [5]},
    {"github_runner_release_slot": 0},
])
def test_supported_layout_refusals(override):
    name = "Require the issuer broker and a supported slot layout"
    assert assertion_passes("slot-policy.yml", name)
    assert not assertion_passes("slot-policy.yml", name, **override)


def test_layout_refusals_apply_only_when_isolation_or_release_routing_is_on():
    name = "Require the issuer broker and a supported slot layout"
    off = {"github_runner_slot_isolation": False, "github_runner_release_slot": 0, "github_runner_jit_broker": "local"}
    assert assertion_passes("slot-policy.yml", name, **off, github_runner_user="root")
    assert not enabled(tasks("slot-policy.yml")[name], **context(**off))


@pytest.mark.parametrize("override", [
    {"github_runner_release_issuer_caller": ""},
    {"github_runner_release_issuer_caller": "bad caller"},
    {"github_runner_release_issuer_caller": "x" * 81},
    {"github_runner_release_issuer_caller": "ci-caller"},
    {"github_runner_release_issuer_key": ""},
    # each derived from the valid key so that exactly one rule is violated
    {"github_runner_release_issuer_key": POLICY_RELEASE_KEY[:31]},
    {"github_runner_release_issuer_key": POLICY_RELEASE_KEY + "x" * 97},
    {"github_runner_release_issuer_key": POLICY_RELEASE_KEY[:-1] + "!"},
    {"github_runner_release_issuer_key": POLICY_RELEASE_KEY + "\n"},
    {"github_runner_release_issuer_key": "ab" * 16},
    {"github_runner_release_issuer_key": POLICY_CI_KEY},
])
def test_release_caller_and_key_refusals(override):
    name = "Validate the release caller and signing key"
    assert assertion_passes("slot-policy.yml", name)
    assert not assertion_passes("slot-policy.yml", name, **override)
    assert "no_log" not in tasks("slot-policy.yml")[name], "a no_log assert would hide its fail_msg"


def test_release_slot_on_the_shared_layout_needs_an_explicit_acknowledgement():
    name = "Refuse a release slot on the shared layout unless the exposure is acknowledged"
    assert DEFAULTS["github_runner_release_slot_exposure_acknowledged"] is False
    assert assertion_passes("slot-policy.yml", name)
    shared = {"github_runner_slot_isolation": False}
    assert not assertion_passes("slot-policy.yml", name, **shared)
    assert not assertion_passes("slot-policy.yml", name, **shared, github_runner_release_slot_exposure_acknowledged="yes")
    assert assertion_passes("slot-policy.yml", name, **shared, github_runner_release_slot_exposure_acknowledged=True)
    assert assertion_passes("slot-policy.yml", name, **shared, github_runner_release_slot=0)


def test_release_caller_checks_are_skipped_without_a_release_slot():
    name = "Validate the release caller and signing key"
    assert assertion_passes("slot-policy.yml", name, github_runner_release_slot=0, github_runner_release_issuer_key="")
    assert not enabled(tasks("slot-policy.yml")[name], **context(**(RELEASE_LAYOUT | {"github_runner_release_slot": 0})))


@pytest.mark.parametrize(("isolation", "marker", "changed"), [
    (True, {"isreg": True, "uid": 0}, False),     # isolated -> isolated: nothing moves
    (False, {"isreg": False}, False),             # shared -> shared
    (False, {}, False),                           # shared, marker lookup skipped
    (True, {"isreg": False}, True),               # shared -> isolated
    (True, {}, True),                             # shared -> isolated, marker lookup skipped
    (True, {"isreg": True, "uid": 1001}, True),   # a marker only root may write
    (False, {"isreg": True, "uid": 0}, True),     # isolated -> shared (rollback)
])
def test_layout_change_matrix(isolation, marker, changed):
    expression = tasks("slot-transition.yml")["Determine whether the runner filesystem layout is changing"]
    template_text = expression["ansible.builtin.set_fact"]["_github_runner_layout_changed"]
    values = context(github_runner_slot_isolation=isolation) | {
        "_github_runner_base": {"stat": {"exists": True}}, "_github_runner_isolated_marker": {"stat": marker}}
    assert render(template_text, **values) is changed
    fresh = values | {"_github_runner_base": {"stat": {"exists": False}}}
    assert render(template_text, **fresh) is False, "a host without a runner tree has nothing to move"


def test_quarantine_runs_only_for_a_real_layout_change_and_clears_shared_containers_on_isolation():
    transition = tasks("slot-transition.yml")
    quarantine = transition["Quarantine the previous runner tree before changing execution identity"]
    changed = context(github_runner_slot_isolation=True) | {"_github_runner_layout_changed": True}
    assert enabled(quarantine, **changed)
    assert not enabled(quarantine, **(changed | {"_github_runner_layout_changed": False}))
    assert not enabled(quarantine, **(changed | {"ansible_check_mode": True}))
    containers = next(task for task in quarantine["block"] if "container" in task["name"])
    assert "docker rm -f" in containers["ansible.builtin.shell"]
    assert enabled(containers, **changed) and not enabled(containers, **(changed | {"github_runner_slot_isolation": False}))
    names = [task["name"] for task in quarantine["block"]]
    assert names.index(containers["name"]) < names.index("Move the previous tree without following job-controlled paths")


def test_layout_marker_is_trusted_by_owner_and_type_not_by_mode():
    transition = tasks("slot-transition.yml")
    lookup = transition["Look for the root-owned isolated layout marker"]
    conditions = " ".join(lookup["when"])
    assert "uid == 0" in conditions and "mode" not in conditions


def test_check_mode_keeps_the_default_layout_unchanged():
    """The new check-mode skips apply only when slot isolation is on, so the shared layout behaves as before."""
    ci = tasks("ci.yml")
    shared = context()
    isolated = context(github_runner_slot_isolation=True)
    for name in ("Read installed runner version (if any)", "Download actions/runner tarball and verify checksum",
                 "Fetch NodeSource signing key"):
        if name not in ci:
            continue
        assert enabled(ci[name], **(shared | {"ansible_check_mode": True})), name
        assert not enabled(ci[name], **(isolated | {"ansible_check_mode": True})), name
        assert enabled(ci[name], **isolated), name
    for name in ("Install configured Claude Code CLI release", "Install Codex CLI release", "Ensure base directories exist"):
        task = ci.get(name)
        if task is not None:
            assert "ansible_check_mode" not in json.dumps(task.get("when", "")), name


def test_retired_slot_accounts_are_stopped_but_only_purged_on_request():
    retire = tasks("slot-retire.yml")
    stop = retire["Stop the isolated account's user manager and Docker daemon"]
    purge = retire["Remove the slot home and image store on explicit rollback purge"]
    values = context(github_runner_slot_isolation=True)
    assert enabled(stop, **values) and not enabled(purge, **values)
    assert not enabled(purge, **(values | {"github_runner_slot_isolation": False}))
    assert enabled(purge, **(values | {"github_runner_slot_isolation": False, "github_runner_slot_isolation_purge_data": True}))


def test_only_inactive_slots_are_retired_while_isolated_and_all_on_rollback():
    include = tasks("slot-transition.yml")["Retire unused isolated slot accounts and stop their user managers"]
    base = context(github_runner_slot_isolation=True, github_runner_slots=4, ansible_check_mode=False) | {
        "_github_runner_active_slots": [1, 2, 3, 4], "_github_runner_slot_state": {"stat": {"exists": True}},
        "_slot_account": "gh-runner-slot5", "ansible_facts": {"getent_passwd": {f"gh-runner-slot{n}": ["x", "90%d" % n] for n in range(1, 6)}}}

    def retires(slot, **overrides):
        values = base | overrides
        values["_slot_account"] = f"gh-runner-slot{slot}"
        return enabled(include, **values, item=slot)

    assert retires(5) and not retires(1) and not retires(4), "a live slot must never be retired while isolated"
    assert not retires(5, ansible_check_mode=True)
    assert not retires(5, _github_runner_slot_state={"stat": {"exists": False}}), "no state directory, nothing to retire"
    assert not retires(5, ansible_facts={"getent_passwd": {}}), "an account that does not exist is skipped"
    rollback = {"github_runner_slot_isolation": False}
    assert all(retires(slot, **rollback) for slot in range(1, 6)), "rollback retires every isolated account"
    stop_unit = tasks("slot-retire.yml")["Stop and disable the unused isolated runner instance"]
    assert enabled(stop_unit, **base, item=5) and not enabled(stop_unit, **base, item=2)


def test_isolated_key_cleanup_runs_only_on_rollback_from_an_isolated_layout():
    quarantine = tasks("slot-transition.yml")["Quarantine the previous runner tree before changing execution identity"]
    cleanup = next(task for task in quarantine["block"] if "issuer key" in task["name"])
    marker = {"_github_runner_isolated_marker": {"stat": {"isreg": True, "uid": 0}}}
    off = context(github_runner_slot_isolation=False) | marker
    assert enabled(cleanup, **off)
    assert not enabled(cleanup, **(context(github_runner_slot_isolation=True) | marker))
    assert not enabled(cleanup, **(off | {"_github_runner_isolated_marker": {"stat": {"isreg": False}}}))


def test_prerequisites_are_checked_before_the_layout_changes():
    ci = [task["name"] for task in yaml.safe_load((ROLE / "tasks/ci.yml").read_text(encoding="utf-8"))]
    prerequisite = ci.index("Check the rootless Docker prerequisites while the old layout is still in place")
    assert prerequisite < ci.index("Prepare the execution layout and stop services during a layout change")
    assert prerequisite < ci.index("Provision isolated slot users and their Docker services")
    profile = (ROLE / "files/apparmor-usr.bin.rootlesskit").read_text(encoding="utf-8")
    assert "/usr/bin/rootlesskit" in profile and "userns," in profile


def test_old_archives_are_pruned_by_age_and_only_below_the_archive():
    prune = tasks("slot-archive-prune.yml")
    find = prune["Find saved runner trees older than the retention period"]["ansible.builtin.find"]
    assert find["paths"].endswith("-archive") and find["recurse"] is False and find["file_type"] == "directory"
    assert DEFAULTS["github_runner_archive_retention_days"] >= 7


def test_unit_file_keeps_the_upstream_rootless_limits():
    unit = (ROLE / "files/gh-runner-docker.service").read_text(encoding="utf-8")
    for directive in ("TimeoutSec=0", "LimitNOFILE=infinity", "LimitNPROC=infinity", "TasksMax=infinity", "Delegate=yes"):
        assert directive in unit


def test_subordinate_id_reservations_avoid_other_accounts_and_keep_existing_ranges(tmp_path):
    source = ROLE / "files/allocate-subids.py"
    allocator = {}
    exec(source.read_text(encoding="utf-8"), allocator)
    path = tmp_path / "subids"
    path.write_text("other:100000:65536\n902:165536:65536\n", encoding="ascii")
    reserve = allocator["reservation"]
    assert reserve(path, "gh-runner-slot1", 901, [231072]) == "231073-296608"
    assert reserve(path, "gh-runner-slot2", 902, []) is None
    with pytest.raises(ValueError, match="Overlapping subordinate IDs"):
        reserve(path, "gh-runner-slot2", 902, [165540])


@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="requires a POSIX bash")
def test_actions_job_container_mount_is_rewritten_for_its_own_daemon(tmp_path):
    wrapper = tmp_path / "docker"
    source = (ROLE / "files/docker-slot").read_text(encoding="utf-8")
    wrapper.write_text(source.replace("exec /usr/bin/docker", "exec printf '%s\\n'"), encoding="utf-8")
    socket = "unix:///run/user/905/docker.sock"
    command = ["bash", str(wrapper), "create", "-v", "/var/run/docker.sock:/var/run/docker.sock:ro", "example"]
    output = subprocess.check_output(command, env={"DOCKER_HOST": socket}, text=True)
    assert output.splitlines() == ["create", "-v", "/run/user/905/docker.sock:/var/run/docker.sock:ro", "example"]


def test_slot_daemon_runs_in_its_own_namespace_behind_a_root_owned_wrapper():
    unit = (ROLE / "files/gh-runner-docker.service").read_text(encoding="utf-8")
    # Published ports are only allocated from the slot's range when dockerd runs inside RootlessKit's namespace.
    assert "Environment=DOCKERD_ROOTLESS_ROOTLESSKIT_DETACH_NETNS=false\n" in unit
    path = re.search(r"^Environment=PATH=(\S+)$", unit, re.MULTILINE)[1].split(":")
    wrapper_dir = f"{DEFAULTS['github_runner_base_dir']}/dockerd-bin"
    assert path[0] == wrapper_dir and "/usr/bin" in path
    # The unit hardcodes the base directory because the isolation policy fixes it.
    assert "github_runner_base_dir == '/opt/gh-runner'" in (ROLE / "tasks/slot-policy.yml").read_text(encoding="utf-8")
    # The daemon is still started by the upstream script, which resolves `dockerd` through that PATH.
    assert "ExecStart=/usr/bin/dockerd-rootless.sh " in unit

    identities = tasks("slot-users.yml")
    directory = identities["Create the immutable path for the slot dockerd wrapper"]["ansible.builtin.file"]
    install = identities["Give each slot daemon its own published-port range"]["ansible.builtin.copy"]
    values = context(github_runner_slot_isolation=True)
    assert render(directory["path"], **values) == wrapper_dir
    assert render(install["dest"], **values) == f"{wrapper_dir}/dockerd"
    for attrs in (directory, install):
        assert attrs["owner"] == attrs["group"] == "root" and int(attrs["mode"], 8) & 0o022 == 0
    assert install["src"] == "dockerd-slot" and identities["Give each slot daemon its own published-port range"]["become"]

    start = tasks("slot-docker.yml")["Start and enable Docker in the slot user manager"]["ansible.builtin.systemd"]
    assert "_github_runner_dockerd_wrapper.changed" in start["state"]
    for changed in (True, False):
        state = render(start["state"], _github_runner_docker_unit={"changed": False},
                       _github_runner_dockerd_wrapper={"changed": changed})
        assert state == ("restarted" if changed else "started")


@pytest.mark.skipif(os.name == "nt" or not shutil.which("sh"), reason="requires a POSIX sh")
def test_each_slot_gets_a_disjoint_port_range_below_the_host_ephemeral_range(tmp_path):
    range_file = tmp_path / "ip_local_port_range"
    uid_map = tmp_path / "uid_map"
    stub = tmp_path / "bin"
    stub.mkdir()
    # Inside RootlessKit's user namespace the process is uid 0 and `id -un` says "root": the wrapper must not
    # use it. A host account lookup by the mapped uid is what identifies the slot.
    (stub / "id").write_text('#!/bin/sh\necho root\n', encoding="utf-8")
    (stub / "getent").write_text(
        '#!/bin/sh\n[ "$1" = passwd ] && [ "$2" = "$FAKE_UID" ] && echo "$FAKE_USER:x:$2:$2::/home:/usr/sbin/nologin"\n'
        "exit 0\n", encoding="utf-8")
    for name in ("id", "getent"):
        (stub / name).chmod(0o755)
    source = (ROLE / "files/dockerd-slot").read_text(encoding="utf-8")
    assert source.count("/proc/sys/net/ipv4/ip_local_port_range") == 1
    assert source.count("/proc/self/uid_map") == 1 and "id -un" not in source.replace("`id -un`", "")
    script = tmp_path / "dockerd"
    script.write_text(source.replace("/proc/sys/net/ipv4/ip_local_port_range", str(range_file))
                      .replace("/proc/self/uid_map", str(uid_map))
                      .replace("exec /usr/bin/dockerd", "exec printf '%s\\n'"), encoding="utf-8")

    def run(user, host_uid="905", mapping=None):
        range_file.write_text("unchanged\n", encoding="utf-8")
        uid_map.write_text(mapping if mapping is not None else f"         0        {host_uid}          1\n"
                           "         1     231072      65536\n", encoding="utf-8")
        env = {"PATH": f"{stub}:/usr/bin:/bin", "FAKE_USER": user, "FAKE_UID": host_uid}
        return subprocess.run(["sh", str(script), "--host=unix:///x.sock"], env=env, capture_output=True, text=True)

    ranges = []
    for slot in range(1, 7):
        result = run(f"gh-runner-slot{slot}")
        assert result.returncode == 0 and result.stdout.splitlines() == ["--host=unix:///x.sock"]
        first, last = map(int, range_file.read_text(encoding="utf-8").split())
        assert last - first == (2767 if slot == 6 else 3999)
        ranges.append((first, last))
    assert ranges[0] == (10000, 13999) and ranges[4] == (26000, 29999)
    assert all(a[1] < b[0] for a, b in zip(ranges, ranges[1:]))
    assert ranges[0][0] > 9999 and ranges[-1][1] < 32768  # the host's own ephemeral range starts at 32768

    for user in ("root", "gh-runner", "gh-runner-slot0", "gh-runner-slot7", "gh-runner-slot10", "gh-runner-slot1x", ""):
        result = run(user)
        assert result.returncode != 0 and result.stdout == "", user
        assert range_file.read_text(encoding="utf-8") == "unchanged\n", user
    # An unreadable or malformed map never reaches the account lookup.
    for mapping in ("", "         1     231072      65536\n", "         0   abc   1\n"):
        result = run("gh-runner-slot1", mapping=mapping)
        assert result.returncode != 0 and result.stdout == "", mapping
        assert range_file.read_text(encoding="utf-8") == "unchanged\n", mapping


@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash") or os.geteuid() == 0, reason="requires bash as a non-root user")
def test_slot_docker_uses_its_own_socket_when_a_script_strips_the_environment(tmp_path):
    # The release build gives docker only PATH/HOME/TMP*; without the default it would use the rootful socket.
    wrapper = tmp_path / "docker"
    source = (ROLE / "files/docker-slot").read_text(encoding="utf-8")
    wrapper.write_text(source.replace("exec /usr/bin/docker", "exec /usr/bin/env"), encoding="utf-8")
    stripped = subprocess.check_output(["bash", str(wrapper)], env={"PATH": "/usr/bin:/bin"}, text=True).splitlines()
    assert f"DOCKER_HOST=unix:///run/user/{os.geteuid()}/docker.sock" in stripped
    explicit = {"PATH": "/usr/bin:/bin", "DOCKER_HOST": "unix:///run/user/905/docker.sock"}
    kept = subprocess.check_output(["bash", str(wrapper)], env=explicit, text=True).splitlines()
    assert "DOCKER_HOST=unix:///run/user/905/docker.sock" in kept
    assert sum(line.startswith("DOCKER_HOST=") for line in kept) == 1
    # An empty value counts as unset, and the job-container mount rewrite then uses the defaulted socket.
    empty = subprocess.check_output(["bash", str(wrapper)], env={"PATH": "/usr/bin:/bin", "DOCKER_HOST": ""}, text=True)
    assert f"DOCKER_HOST=unix:///run/user/{os.geteuid()}/docker.sock" in empty.splitlines()
    wrapper.write_text(source.replace("exec /usr/bin/docker", "exec printf '%s\\n'"), encoding="utf-8")
    mount = ["bash", str(wrapper), "create", "-v", "/var/run/docker.sock:/var/run/docker.sock", "example"]
    created = subprocess.check_output(mount, env={"PATH": "/usr/bin:/bin"}, text=True).splitlines()
    assert created[2] == f"/run/user/{os.geteuid()}/docker.sock:/var/run/docker.sock"
