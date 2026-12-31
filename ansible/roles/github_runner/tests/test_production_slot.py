"""Offline tests of the production unit and its privileged reset boundary."""

import os
import signal
import stat
from types import SimpleNamespace
from unittest.mock import mock_open, patch

import pytest

from test_gh_runner_slot_isolation import (
    ROLE, RELEASE_LAYOUT, assertion_passes, context, enabled, evaluate, render, tasks, template,
)


PRODUCTION = dict(RELEASE_LAYOUT, github_runner_slots=6, github_runner_production_slot=6,
                  github_runner_production_issuer_caller="netcup-runner-1-production",
                  github_runner_production_issuer_key="0123456789abcdef" * 2)


def test_production_requires_isolation_and_unique_labels():
    layout = "Require the issuer broker and a supported slot layout"
    assert assertion_passes("slot-policy.yml", layout, **PRODUCTION)
    for change in ({"github_runner_slot_isolation": False}, {"github_runner_slots": 5},
                   {"github_runner_retired_slots": [6]}, {"github_runner_production_slot": 5},
                   {"github_runner_release_slot": 0}, {"github_runner_slots": 7}):
        assert not assertion_passes("slot-policy.yml", layout, **(PRODUCTION | change))
    task = tasks("slot-policy.yml")["Validate each slot against the issuer's release routing layout"]
    values = context(**PRODUCTION)
    labels = render(task["vars"]["_slot_labels"], **values)
    assert labels == values["_github_runner_issuer_slot_labels"] | {6: "netcup-production"}
    condition, = task["ansible.builtin.assert"]["that"]
    for i in range(1, 7):
        assert evaluate(condition, item=i, _slot_labels=labels, **values)
        assert not evaluate(condition, item=i, _slot_labels=labels | {i: "netcup-production,netcup"}, **values)


def test_the_signer_is_validated_and_the_label_is_reserved():
    signer = "Validate the dedicated production signer"
    assert assertion_passes("slot-policy.yml", signer, **PRODUCTION)
    for change in ({"github_runner_production_issuer_caller": "netcup-runner-1-deploy"},
                   {"github_runner_release_issuer_caller": "netcup-runner-1-production"},
                   {"github_runner_production_issuer_key": "short"},
                   {"github_runner_production_issuer_key": "x" * 40},
                   {"github_runner_production_issuer_key": PRODUCTION["github_runner_issuer_key"]},
                   {"github_runner_production_issuer_key": PRODUCTION["github_runner_release_issuer_key"]}):
        assert not assertion_passes("slot-policy.yml", signer, **(PRODUCTION | change)), change
    reserve = "Reserve the production label for the production slot"
    assert assertion_passes("ci.yml", reserve, **PRODUCTION)
    assert assertion_passes("ci.yml", reserve, **PRODUCTION,
                            github_runner_slot_extra_labels={6: "netcup-production"})
    for change in ({"github_runner_labels": "self-hosted, netcup-production"},
                   {"github_runner_slot_extra_labels": {5: "netcup-deploy, Netcup-Production"}},
                   {"github_runner_slot_extra_labels": {6: "netcup-production"}, "github_runner_production_slot": 0}):
        assert not assertion_passes("ci.yml", reserve, **(PRODUCTION | change)), change


MERGED = dict(PRODUCTION, github_runner_slots=5, github_runner_retired_slots=[6], github_runner_production_slot=0)
BOTH = "netcup-deploy,netcup-production"


def placement_accepted(values, labels=None):
    """The two assertions that decide where the production label may sit, over every active slot."""
    task = tasks("slot-policy.yml")["Validate each slot against the issuer's release routing layout"]
    labels = labels or render(task["vars"]["_slot_labels"], **values)
    condition, = task["ansible.builtin.assert"]["that"]
    active = [i for i in range(1, values["github_runner_slots"] + 1) if i not in values["github_runner_retired_slots"]]
    return (assertion_passes("ci.yml", "Reserve the production label for the production slot", **values)
            and all(evaluate(condition, item=i, _slot_labels=labels, **values) for i in active))


def test_without_a_production_slot_the_release_slot_carries_both_labels():
    layout = "Require the issuer broker and a supported slot layout"
    values = context(**MERGED)
    assert assertion_passes("slot-policy.yml", layout, **MERGED)
    labels = render(tasks("slot-policy.yml")["Validate each slot against the issuer's release routing layout"]
                    ["vars"]["_slot_labels"], **values)
    assert [i for i, names in labels.items() if "netcup-production" in names] == [5]
    assert labels[5] == BOTH
    assert placement_accepted(values)
    assert placement_accepted(context(**MERGED, github_runner_slot_extra_labels=labels))


def test_every_other_placement_of_the_production_label_is_refused():
    base = dict(context(**PRODUCTION)["_github_runner_issuer_slot_labels"])
    split = base | {6: "netcup-production"}
    merged = base | {5: BOTH}
    for name, state, labels in (
        ("no holder", MERGED, base),
        ("a ci slot", MERGED, base | {1: base[1] + ",netcup-production"}),
        ("production only on the release slot", MERGED, base | {5: "netcup-production"}),
        ("both holders", PRODUCTION, split | {5: BOTH}),
        ("release slot while slot six exists", PRODUCTION, base | {5: BOTH, 6: "netcup-deploy"}),
    ):
        values = context(**state, github_runner_slot_extra_labels=labels)
        assert not placement_accepted(values, labels), name
    assert placement_accepted(context(**MERGED, github_runner_slot_extra_labels=merged), merged)
    assert placement_accepted(context(**PRODUCTION, github_runner_slot_extra_labels=split), split)


def test_a_switch_of_layouts_restarts_the_release_slot_until_the_restart_is_recorded():
    start = tasks("slot-start.yml")
    order = list(start)
    names = ("Read the layout the release slot was last started for",
             "Start or reload active runner slots without waiting on the drain marker",
             "Record that the release slot carries the production label too",
             "Drop that record while a production slot exists")
    assert [order.index(name) for name in names] == sorted(order.index(name) for name in names)
    read, run, record, drop = (start[name] for name in names)
    assert read["ansible.builtin.stat"]["path"] == record["ansible.builtin.copy"]["dest"]
    assert drop["ansible.builtin.file"]["path"] == record["ansible.builtin.copy"]["dest"]
    assert drop["ansible.builtin.file"]["state"] == "absent"
    assert not any("release-slot-merged" in str(task) for task in tasks("ci.yml").values())

    split, merged = context(**PRODUCTION), context(**MERGED)
    assert enabled(record, **merged) and not enabled(record, **split)
    assert enabled(drop, **split) and not enabled(drop, **merged)

    state = run["ansible.builtin.systemd"]["state"]
    quiet = {"_runner_needs_update": False, "_github_runner_unit": {"changed": False},
             "_github_runner_issuer_config": {"changed": False}, "_production_unit": {"changed": False}}
    # The record still names the other layout, also on the run after one that stopped before the restart.
    for values, recorded, restarts in ((split, False, False), (split, True, True),
                                       (merged, True, False), (merged, False, True)):
        for item in range(1, 6):
            expected = "restarted" if restarts and item == 5 else "started"
            rendered = render(state, item=item, _github_runner_merged_record={"stat": {"exists": recorded}},
                              **values, **quiet)
            assert rendered.strip() == expected, (values["github_runner_production_slot"], recorded, item)


def test_only_root_can_sign_after_reset():
    values = context(**PRODUCTION)
    unit = template("gh-runner@.service.j2", _production_instance=True, **values)
    assert unit.index("ExecStartPre=+/usr/bin/python3 -I /usr/local/sbin/gh-runner-reset-production") < (
        unit.index("docker info")) < unit.index("ExecStartPre=+/bin/bash") < unit.index("jit-config.sh")
    assert unit.count("jit-config.sh \"") == 1
    assert "umask 077; /opt/gh-runner/bin/jit-config.sh" in unit
    assert "chown gh-runner-slot6 /run/gh-runner-production/jit" in unit
    assert "ExecStartPre=+/bin/rm /run/gh-runner-production/jit" in unit
    for name, kind, mode in (("Protect the production signer directory", "file", "0700"),
                             ("Install the production reset", "copy", "0700")):
        installed = tasks("slot-production.yml")[name]["ansible.builtin." + kind]
        assert installed["owner"] == installed["group"] == "root" and installed["mode"] == mode
    assert "User=gh-runner-slot%i" in unit
    assert template("gh-runner@.service.j2", **values) == template(
        "gh-runner@.service.j2", **context(**RELEASE_LAYOUT))
    production = tasks("slot-production.yml")
    signer = production["Install the production signer for root only"]
    copy = signer["ansible.builtin.copy"]
    assert signer["no_log"] and copy["owner"] == copy["group"] == "root" and copy["mode"] == "0600"
    deny = production["Deny scheduling by the production user"]
    assert deny["loop"] == ["cron", "at"]
    # Creating a missing at.deny would open `at` to every other account.
    for item, exists, edited in (("cron", False, True), ("at", True, True), ("at", False, False)):
        assert evaluate(deny["when"], item=item, _production_at_deny={"stat": {"exists": exists}}) is edited
    keys = tasks("ci.yml")["Deploy issuer caller key"]["loop"]
    assert render(keys, **context(**PRODUCTION, _github_runner_active_slots=[1, 2, 3, 4, 5, 6])) == [1, 2, 3, 4, 5]
    docker = tasks("slot-users.yml")["Enable the Docker user service for each slot"]["when"]
    assert evaluate(docker, item=5, **values) and not evaluate(docker, item=6, **values)
    assert production["Exclude production from explicit allow lists"]["ansible.builtin.lineinfile"]["state"] == "absent"
    client = {"__name__": "test"}
    exec(template("ci-issue-jit.py.j2", **values), client)
    assert client["NAME"].fullmatch("netcup-runner-1-slot6")
    with patch("builtins.open", mock_open(read_data="x" * 32)) as opened, patch.object(
        client["json"], "loads", return_value=dict(host="127.0.0.1", port=9999, caller="ci",
                                                   release_slot=5, release_caller="deploy")
    ):
        for slot, caller in enumerate(["ci"] * 4 + ["deploy", "netcup-runner-1-production"], 1):
            assert client["load"](slot)[2] == caller
            path = opened.call_args.args[0]
            assert path == (copy["dest"] if slot == 6 else f"{client['BASE_DIR']}/issuer-keys/{slot}/key")


@pytest.fixture
def helper():
    scope = {"__name__": "test"}
    exec((ROLE / "files/reset-production.py").read_text(encoding="utf-8"), scope)
    return scope


def test_reset_refuses_other_accounts_and_overlapping_ranges(helper, monkeypatch):
    # As root, so that the argument check itself refuses and not only the user check.
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    for args in ([], ["root"], ["gh-runner-slot5"], ["gh-runner-slot6", "extra"]):
        with pytest.raises(SystemExit, match="production_reset_identity"):
            helper["reset"](args)
    users = [SimpleNamespace(pw_uid=906)]
    data = "906:100000:65536\ngh-runner-slot6:300000:100\n"
    for bad in ("", data + "other:165535:1", data + "906:900:10"):
        with pytest.raises(ValueError):
            helper["reservations"](906, users, bad)
    owners = helper["reservations"](906, users, data)
    for uid in (906, 100000, 165535, 300099):
        assert helper["slot_process"](f"Uid:\t1\t{uid}\t1\t1\n".encode(), owners)
        assert helper["owned"](uid, owners)
    assert not helper["owned"](165536, owners)


def test_cleanup_only_after_quiescence_and_restart_only_after_complete_cleanup(helper, monkeypatch):
    calls = []
    monkeypatch.setitem(helper, "identity", lambda args: (906, 906, []))
    monkeypatch.setitem(helper, "restart", lambda uid, gid: calls.append("restart"))
    monkeypatch.setitem(helper, "empty", lambda path, *args: calls.append(path))
    monkeypatch.setitem(helper, "unmount", lambda owners: calls.append("unmounted"))
    monkeypatch.setitem(helper, "quiesce", lambda *args: 1 / 0)
    with pytest.raises(SystemExit, match="production_reset_processes"):
        helper["reset"]([])
    assert calls == []
    monkeypatch.setitem(helper, "quiesce", lambda *args: calls.append("stopped"))
    monkeypatch.setitem(helper, "SHARED", ())
    monkeypatch.setitem(helper, "remove_ipc", lambda owners: calls.append("ipc"))
    monkeypatch.setitem(helper, "HANDOFF", None)
    with pytest.raises(SystemExit, match="production_reset_handoff"):
        helper["reset"]([])
    assert calls == ["stopped", "unmounted", helper["HOME"], helper["RUNNER"], *helper["TEMP"], "ipc"]


def test_a_failed_cleanup_never_starts_docker(helper, monkeypatch):
    calls = []
    monkeypatch.setitem(helper, "identity", lambda args: (906, 906, []))
    monkeypatch.setitem(helper, "quiesce", lambda *args: None)
    monkeypatch.setitem(helper, "unmount", lambda owners: None)
    monkeypatch.setitem(helper, "restart", lambda uid, gid: calls.append("restart"))
    monkeypatch.setitem(helper, "empty", lambda path, *args: 1 / 0)
    with pytest.raises(SystemExit, match="production_reset_home"):
        helper["reset"]([])
    assert calls == []


@pytest.mark.skipif(not hasattr(signal, "SIGKILL"), reason="POSIX signals")
def test_quiesce_kills_subordinate_processes_and_refuses_what_survives(helper, tmp_path, monkeypatch):
    group = tmp_path / "sys/fs/cgroup/user.slice/user-906.slice"
    group.mkdir(parents=True)
    (group / "cgroup.kill").touch()
    (group / "cgroup.events").write_text("populated 0\n")
    for pid, uid in (("11", 100001), ("12", 4000)):
        (tmp_path / "proc" / pid).mkdir(parents=True)
        (tmp_path / "proc" / pid / "status").write_text(f"Uid:\t{uid}\t{uid}\t{uid}\t{uid}\n")
    calls, killed, handles = [], [], {}

    def pidfd_open(pid):
        fd = os.open(os.devnull, os.O_RDONLY)
        handles[fd] = pid
        return fd

    def send(fd, number):
        killed.append((handles[fd], number))
        (tmp_path / "proc" / str(handles[fd]) / "status").unlink()

    monkeypatch.setitem(helper, "Path", lambda value: tmp_path / str(value).lstrip("/"))
    monkeypatch.setitem(helper, "command", lambda *args: calls.append(args))
    monkeypatch.setitem(helper, "time", SimpleNamespace(sleep=lambda seconds: None))
    monkeypatch.setattr(os, "pidfd_open", pidfd_open, raising=False)
    monkeypatch.setattr(signal, "pidfd_send_signal", send, raising=False)
    owners = [range(906, 907), range(100000, 165536)]
    helper["quiesce"](906, owners)
    assert killed == [(11, signal.SIGKILL)]
    assert (group / "cgroup.kill").read_bytes() == b"1"
    assert calls == [("/usr/bin/systemctl", "stop", "--no-block", "user-906.slice"),
                     ("/usr/bin/systemctl", "stop", "user-906.slice", "user@906.service",
                      "user-runtime-dir@906.service")]
    (group / "cgroup.events").write_text("populated 1\n")
    with pytest.raises(ValueError):
        helper["quiesce"](906, owners)
    (group / "cgroup.events").write_text("populated 0\n")
    (tmp_path / "run/user/906").mkdir(parents=True)
    with pytest.raises(ValueError):
        helper["quiesce"](906, owners)


def test_only_the_accounts_system_v_objects_are_removed(helper, tmp_path, monkeypatch):
    base = tmp_path / "proc/sysvipc"
    base.mkdir(parents=True)
    (base / "shm").write_text("key shmid uid cuid\n0 5 906 0\n0 6 0 0\n")
    (base / "sem").write_text("key semid uid cuid\n0 7 0 100000\n")
    (base / "msg").write_text("key msqid uid cuid\n")
    calls = []
    monkeypatch.setitem(helper, "Path", lambda value: tmp_path / str(value).lstrip("/"))
    monkeypatch.setitem(helper, "command", lambda *args: calls.append(args))
    helper["remove_ipc"]([range(906, 907), range(100000, 165536)])
    assert calls == [("/usr/bin/ipcrm", "-m", "5"), ("/usr/bin/ipcrm", "-s", "7")]


def test_docker_starts_with_linger_and_without_a_login_session(helper, monkeypatch):
    calls = []
    monkeypatch.setitem(helper, "command", lambda *args: calls.append(args))
    helper["restart"](906, 907)
    assert calls[0] == ("/usr/bin/loginctl", "enable-linger", "gh-runner-slot6")
    assert calls[1] == ("/usr/bin/systemctl", "start", "user@906.service")
    assert calls[2][:4] == ("/usr/bin/setpriv", "--reuid=906", "--regid=907", "--clear-groups")
    assert calls[2][-3:] == ("--user", "start", "gh-runner-docker.service")
    assert not any(arg.startswith("--machine") for call in calls for arg in call)


@pytest.mark.skipif(not os.path.isdir("/proc/self/fdinfo"), reason="Linux descriptor APIs")
def test_foreign_file_in_a_temporary_directory_does_not_block_the_slot(helper, tmp_path, monkeypatch):
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "foreign").touch()
    shared.chmod(0o777)
    seen, taken = [], []
    monkeypatch.setitem(helper, "owned", lambda uid, owners: seen.append(uid) is None and len(seen) == 1)
    monkeypatch.setattr(os, "fchown", lambda fd, uid, gid: taken.append((uid, gid)))
    fd = os.open(tmp_path, os.O_DIRECTORY)
    try:
        helper["clean"](fd, [], helper["mount_id"](fd), "temporary")
    finally:
        os.close(fd)
    assert (shared / "foreign").exists() and taken == [(0, 0)]
    assert stat.S_IMODE(shared.stat().st_mode) == 0o700


@pytest.mark.skipif(not os.path.isdir("/proc/self/fdinfo"), reason="Linux descriptor APIs")
def test_a_closed_foreign_directory_is_not_entered(helper, tmp_path, monkeypatch):
    closed = tmp_path / "closed"
    closed.mkdir(mode=0o700)
    closed.chmod(0o700)
    listed, real = [], os.listdir
    monkeypatch.setattr(os, "listdir", lambda fd: listed.append(fd) or real(fd))
    monkeypatch.setitem(helper, "owned", lambda uid, owners: False)
    fd = os.open(tmp_path, os.O_DIRECTORY)
    try:
        helper["clean"](fd, [], helper["mount_id"](fd), "temporary")
    finally:
        os.close(fd)
    assert listed == [fd] and closed.exists()


@pytest.mark.skipif(not os.path.isdir("/proc/self/fdinfo"), reason="Linux descriptor APIs")
def test_cleanup_unlinks_links_without_traversal(helper, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    marker = outside / "keep"
    marker.touch()
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "link").symlink_to(outside)
    (tree / "cache").mkdir()
    (tree / "cache/image").touch()
    fd = os.open(tree, os.O_DIRECTORY)
    try:
        helper["clean"](fd, [range(os.getuid(), os.getuid() + 1)], helper["mount_id"](fd), "private")
    finally:
        os.close(fd)
    assert not list(tree.iterdir()) and marker.exists()


def test_only_the_accounts_fuse_mounts_are_detached_children_first(helper, tmp_path, monkeypatch):
    (tmp_path / "proc/self").mkdir(parents=True)
    (tmp_path / "proc/self/mountinfo").write_bytes(
        b"1 0 8:1 / /tmp/a rw shared:1 - fuse.sshfs x rw,user_id=906,group_id=906\n"
        b"2 1 8:1 / /tmp/a/with\\040space rw - fuse s rw,user_id=100000\n"
        b"3 0 8:1 / /tmp/other rw - fuse s rw,user_id=4000\n"
        b"4 0 8:1 / /tmp/disk rw - ext4 /dev/sda rw,user_id=906\n")
    calls = []
    monkeypatch.setitem(helper, "Path", lambda value: tmp_path / str(value).lstrip("/"))
    monkeypatch.setitem(helper, "command", lambda *args: calls.append(args))
    helper["unmount"]([range(906, 907), range(100000, 165536)])
    assert calls == [("/usr/bin/umount", "--lazy", "--", "/tmp/a/with space"),
                     ("/usr/bin/umount", "--lazy", "--", "/tmp/a")]


@pytest.mark.skipif(not os.path.isdir("/proc/self/fdinfo"), reason="Linux descriptor APIs")
def test_the_home_is_replaced_and_keeps_nothing_the_account_set_on_it(helper, tmp_path, monkeypatch):
    class Home:
        parents, parent, name = (), tmp_path, "home"

        def __fspath__(self):
            return str(tmp_path / "home")

    home = Home()
    (tmp_path / "home").mkdir()
    (tmp_path / "home/cache").mkdir()
    (tmp_path / "home.new").mkdir()
    os.setxattr(home, "user.job", b"left behind")
    before = os.stat(home).st_ino
    monkeypatch.setitem(helper, "HOME", home)
    uid, gid = os.getuid(), os.getgid()
    with pytest.raises(ValueError):
        helper["empty"](home, uid, gid, [range(uid + 1, uid + 2)])
    helper["empty"](home, uid, gid, [range(uid, uid + 1)])
    after = os.stat(home)
    assert after.st_ino != before and stat.S_IMODE(after.st_mode) == 0o700
    assert not os.listxattr(home) and not os.listdir(home) and not (tmp_path / "home.new").exists()


@pytest.mark.skipif(not os.path.isdir("/proc/self/fdinfo"), reason="Linux descriptor APIs")
def test_a_very_deep_tree_is_removed(helper, tmp_path):
    tree = tmp_path / "tree"
    tree.mkdir()
    fd = os.open(tree, os.O_DIRECTORY)
    try:
        current = os.dup(fd)
        for _ in range(3000):
            os.mkdir("d", dir_fd=current)
            child = os.open("d", os.O_DIRECTORY, dir_fd=current)
            os.close(current)
            current = child
        os.close(current)
        helper["purge"](fd, [range(os.getuid(), os.getuid() + 1)], helper["mount_id"](fd), "private")
        assert not os.listdir(fd)
    finally:
        os.close(fd)


def test_identity_accepts_only_the_intact_slot_account(helper, monkeypatch):
    pwd, grp = pytest.importorskip("pwd"), pytest.importorskip("grp")
    tree = {"base": (0, stat.S_IFDIR | 0o755), "base/bin": (0, stat.S_IFDIR | 0o755),
            "base/bin/jit-config.sh": (0, stat.S_IFREG | 0o755), "base/bin/ci-issue-jit": (0, stat.S_IFREG | 0o700)}

    class Node:
        def __init__(self, name):
            self.name = name

        parent = property(lambda self: Node(self.name.rpartition("/")[0]))

        def __eq__(self, other):
            return self.name == other.name

        def __truediv__(self, part):
            return Node(self.name + "/" + part)

        def lstat(self):
            return SimpleNamespace(st_uid=tree[self.name][0], st_mode=tree[self.name][1])

    account = {"pw_name": "gh-runner-slot6", "pw_uid": 906, "pw_gid": 907, "pw_dir": str(helper["HOME"]),
               "pw_shell": "/usr/sbin/nologin"}
    group, extra = {"gr_name": "gh-runner-slot6"}, []
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(pwd, "getpwnam", lambda name: SimpleNamespace(**account))
    monkeypatch.setattr(pwd, "getpwall", lambda: [SimpleNamespace(**account), *extra])
    monkeypatch.setattr(grp, "getgrgid", lambda gid: SimpleNamespace(**group))
    monkeypatch.setitem(helper, "RUNNER", Node("base/slot-6"))
    monkeypatch.setitem(helper, "Path", lambda value: SimpleNamespace(
        read_text=lambda encoding: "gh-runner-slot6:100000:65536\n"))
    check = helper["identity"]
    assert check(["gh-runner-slot6"]) == (906, 907, [range(906, 907), range(100000, 165536)])

    def refused():
        with pytest.raises(ValueError):
            check(["gh-runner-slot6"])

    for name, (uid, mode) in list(tree.items()):
        swapped = stat.S_IFREG | 0o755 if stat.S_ISDIR(mode) else stat.S_IFDIR | 0o755
        for bad in ((1000, mode), (uid, mode | 0o002), (uid, mode | 0o020), (uid, swapped)):
            tree[name] = bad
            refused()
        tree[name] = (uid, mode)
    for values, key, bad in ((account, "pw_dir", "/home/x"), (account, "pw_shell", "/bin/sh"),
                             (account, "pw_uid", 0), (group, "gr_name", "docker")):
        good, values[key] = values[key], bad
        refused()
        values[key] = good
    extra.append(SimpleNamespace(pw_name="alias", pw_uid=906))
    refused()
    extra.clear()
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    refused()


@pytest.mark.skipif(not os.path.isdir("/proc/self/fdinfo"), reason="Linux descriptor APIs")
def test_each_folder_is_emptied_only_in_its_expected_shape(helper, tmp_path, monkeypatch):
    folder = tmp_path / "folder"
    folder.mkdir()

    class Fixed:
        parents, parent, name = (), tmp_path, "folder"

        def __fspath__(self):
            return str(folder)

    fixed, areas, real = Fixed(), [], os.fstat
    owner = {"uid": 0}

    def fstat(fd):
        info = real(fd)
        return SimpleNamespace(st_uid=owner["uid"], st_gid=info.st_gid, st_mode=info.st_mode,
                               st_dev=info.st_dev, st_ino=info.st_ino)

    monkeypatch.setattr(os, "fstat", fstat)
    monkeypatch.setitem(helper, "purge", lambda fd, owners, mount, area: areas.append(area))
    gid = os.getgid()

    def empty(mode, group=gid):
        folder.chmod(mode)
        helper["empty"](fixed, 906, group, [])

    def refused(*args):
        with pytest.raises(ValueError):
            empty(*args)

    monkeypatch.setitem(helper, "RUNNER", fixed)
    empty(0o1770)
    refused(0o770)
    refused(0o1777)
    refused(0o1770, gid + 1)
    owner["uid"] = 1000
    refused(0o1770)
    owner["uid"] = 0
    monkeypatch.setitem(helper, "mount_id", lambda fd: fd)
    refused(0o1770)  # a mount of its own
    monkeypatch.setitem(helper, "RUNNER", None)
    monkeypatch.setitem(helper, "TEMP", (fixed,))
    empty(0o1777)
    refused(0o777)
    owner["uid"] = 1000
    refused(0o1777)
    assert areas == ["runner", "temporary"]
    owner["uid"] = 0
    fixed.parents = (SimpleNamespace(lstat=lambda: SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | 0o777)),)
    refused(0o1777)


@pytest.mark.skipif(not os.path.isdir("/proc/self/fdinfo"), reason="Linux descriptor APIs")
def test_the_distribution_in_the_runner_folder_stays_and_must_not_be_writable(helper, tmp_path, monkeypatch):
    (tmp_path / "bin").mkdir()
    mode, real = {"value": stat.S_IFDIR | 0o755}, os.stat
    monkeypatch.setattr(os, "stat", lambda name, **kw: SimpleNamespace(st_uid=0, st_mode=mode["value"]))
    fd = os.open(tmp_path, os.O_DIRECTORY)
    try:
        helper["clean"](fd, [], helper["mount_id"](fd), "runner")
        mode["value"] = stat.S_IFDIR | 0o775
        with pytest.raises(ValueError):
            helper["clean"](fd, [], helper["mount_id"](fd), "runner")
    finally:
        os.close(fd)
        monkeypatch.setattr(os, "stat", real)
    assert (tmp_path / "bin").is_dir()


def test_the_handoff_folder_is_root_owned_emptied_and_closed_to_others(helper, monkeypatch):
    events, found = [], {}

    class Handoff:
        def mkdir(self, mode, exist_ok):
            events.append(("mkdir", mode))

        def lstat(self):
            return SimpleNamespace(**found)

        def __truediv__(self, name):
            return SimpleNamespace(unlink=lambda missing_ok: events.append(("unlink", name)))

        def chmod(self, mode):
            events.append(("chmod", mode))

    monkeypatch.setitem(helper, "identity", lambda args: (906, 907, []))
    for name in ("quiesce", "unmount", "empty", "remove_ipc"):
        monkeypatch.setitem(helper, name, lambda *args: None)
    monkeypatch.setitem(helper, "SHARED", ())
    monkeypatch.setitem(helper, "HANDOFF", Handoff())
    monkeypatch.setitem(helper, "restart", lambda uid, gid: events.append("restart"))
    monkeypatch.setattr(os, "chown", lambda path, uid, gid: events.append(("chown", uid, gid)), raising=False)
    found.update(st_uid=0, st_mode=stat.S_IFDIR | 0o710)
    helper["reset"]([])
    assert events == [("mkdir", 0o700), ("unlink", "jit"), ("chown", 0, 907), ("chmod", 0o710), "restart"]
    for uid, mode in ((906, stat.S_IFDIR | 0o700), (0, stat.S_IFDIR | 0o777), (0, stat.S_IFLNK | 0o700)):
        events.clear()
        found.update(st_uid=uid, st_mode=mode)
        with pytest.raises(SystemExit, match="production_reset_handoff"):
            helper["reset"]([])
        assert events == [("mkdir", 0o700)]
