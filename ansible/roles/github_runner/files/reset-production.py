#!/usr/bin/python3 -I
"""Root preflight for the fixed production instance. Never log job-controlled text."""

import errno
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import time

ACCOUNT = "gh-runner-slot6"
HOME = Path("/var/lib/gh-runner-slots") / ACCOUNT
RUNNER = Path("/opt/gh-runner/slot-6")
HANDOFF = Path("/run/gh-runner-production")
TEMP = (Path("/tmp"), Path("/var/tmp"), Path("/dev/shm"))
# Shared only where the distribution makes them world-writable.
SHARED = (Path("/run/lock"), Path("/dev/mqueue"), Path("/var/crash"))
# Recursion and open descriptors stay bounded however deep a job nests its directories.
DEPTH = 64


def require(ok):
    if not ok:
        raise ValueError()


def identity(args):
    require(args == [ACCOUNT] and os.geteuid() == 0)
    # Refuse a stale instance after a rollback to a user-owned broker tree.
    broker = RUNNER.parent / "bin"
    for path in (RUNNER.parent, broker, broker / "jit-config.sh", broker / "ci-issue-jit"):
        info = path.lstat()
        require(info.st_uid == 0 and not info.st_mode & 0o022)
        require(stat.S_ISDIR(info.st_mode) if path in (RUNNER.parent, broker) else stat.S_ISREG(info.st_mode))
    import pwd
    import grp
    user = pwd.getpwnam(ACCOUNT)
    uid = user.pw_uid
    require(user.pw_name == ACCOUNT and uid > 0 and user.pw_gid > 0
            and user.pw_dir == str(HOME) and user.pw_shell == "/usr/sbin/nologin"
            and grp.getgrgid(user.pw_gid).gr_name == ACCOUNT)
    users = pwd.getpwall()
    require([u.pw_name for u in users if u.pw_uid == uid] == [ACCOUNT])
    owners = reservations(uid, users, Path("/etc/subuid").read_text("ascii"))
    return uid, user.pw_gid, owners


def reservations(uid, users, data):
    own = []
    others = [range(u.pw_uid, u.pw_uid + 1) for u in users]
    for line in data.splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        name, first, size = line.strip().split(":")
        first, size = int(first), int(size)
        require(first > 0 and size > 0 and first + size < 2**32)
        target = own if name in (ACCOUNT, str(uid)) else others
        target.append(range(first, first + size))
    require(any(len(r) >= 65536 for r in own))
    for r in own:
        require(all(r.stop <= s.start or s.stop <= r.start for s in others))
        others.append(r)
    return [range(uid, uid + 1), *own]


def owned(value, owners):
    return any(value in r for r in owners)


def command(*args):
    subprocess.run(args, check=True, timeout=90, cwd="/", stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def slot_process(status, owners):
    for line in status.splitlines():
        if line.startswith(b"Uid:"):
            ids = line.split()[1:]
            require(len(ids) == 4)
            return any(owned(int(value), owners) for value in ids)
    raise ValueError()


def quiesce(uid, owners):
    unit = f"user-{uid}.slice"
    group = Path("/sys/fs/cgroup/user.slice") / unit
    command("/usr/bin/systemctl", "stop", "--no-block", unit)
    # Kill the whole subtree, including delegated container cgroups, even
    # when the daemon or a user unit refuses a graceful stop.
    try:
        fd = os.open(group / "cgroup.kill", os.O_WRONLY)
    except FileNotFoundError:
        require(not group.exists())
    else:
        try:
            require(os.write(fd, b"1") == 1)
        finally:
            os.close(fd)
    command("/usr/bin/systemctl", "stop", unit, f"user@{uid}.service",
            f"user-runtime-dir@{uid}.service")
    for _ in range(50):
        found = False
        for proc in Path("/proc").iterdir():
            if not proc.name.isdecimal():
                continue
            try:
                pidfd = os.pidfd_open(int(proc.name))
                try:
                    if slot_process((proc / "status").read_bytes(), owners):
                        found = True
                        signal.pidfd_send_signal(pidfd, signal.SIGKILL)
                finally:
                    os.close(pidfd)
            except (FileNotFoundError, ProcessLookupError):
                continue
        if not found:
            try:
                events = (group / "cgroup.events").read_text().splitlines()
            except FileNotFoundError:
                events = None
            require(events is None or "populated 0" in events)
            require(not Path(f"/run/user/{uid}").exists())
            return
        time.sleep(0.1)
    raise ValueError()


def unmount(owners):
    """A FUSE mount outlives its dead server and would fail every later reset. Children go first."""
    for line in reversed(Path("/proc/self/mountinfo").read_bytes().splitlines()):
        fields, _, tail = line.partition(b" - ")
        kind, _, options = tail.split(b" ", 2)
        if kind.startswith(b"fuse") and any(
                o.startswith(b"user_id=") and owned(int(o[8:]), owners) for o in options.split(b",")):
            point = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), fields.split(b" ")[4])
            command("/usr/bin/umount", "--lazy", "--", os.fsdecode(point))


def mount_id(fd):
    for line in Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines():
        if line.startswith("mnt_id:"):
            return int(line.split()[1])
    raise ValueError()


def seize(fd, name, entry):
    """Take a directory that still holds other users' files away from the account."""
    child = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
    try:
        require(os.path.samestat(entry, os.fstat(child)))
        os.fchown(child, 0, 0)
        os.fchmod(child, 0o700)
    finally:
        os.close(child)


def clean(fd, owners, mount, area, top=None, depth=0):
    """Delete what the account left here; True when a deeper tree was lifted to the top for another pass."""
    top = fd if top is None else top
    moved = False
    for name in os.listdir(fd):
        try:
            entry = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if area == "runner" and entry.st_uid == 0:
                # The sticky root directory protects the installed distribution.
                require(not entry.st_mode & 0o022 or stat.S_ISLNK(entry.st_mode))
                continue
            remove = owned(entry.st_uid, owners)
            if area != "temporary":
                require(remove)
            # Only a shared temporary directory holds entries that are not the account's. Their owners may
            # change them at any time, so such an entry is left alone instead of failing the reset.
            shared = not remove
            if stat.S_ISDIR(entry.st_mode):
                if shared and (not entry.st_mode & 0o011 or depth >= DEPTH):
                    continue  # closed to the account, or too deep in a tree that is not its own
                if depth >= DEPTH:
                    os.rename(name, f".reset-{os.urandom(16).hex()}", src_dir_fd=fd, dst_dir_fd=top)
                    moved = True
                    continue
                try:
                    child = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                except OSError:
                    if shared:
                        continue
                    raise
                try:
                    if not os.path.samestat(entry, os.fstat(child)) or mount_id(child) != mount:
                        require(shared)
                        continue
                    moved |= clean(child, owners, mount, "private" if area == "runner" else area, top, depth + 1)
                finally:
                    os.close(child)
            if remove:
                current = os.stat(name, dir_fd=fd, follow_symlinks=False)
                require(os.path.samestat(entry, current))
                if stat.S_ISDIR(entry.st_mode):
                    try:
                        os.rmdir(name, dir_fd=fd)
                    except OSError as error:
                        # Other users' files in a shared temporary directory are not ours to delete and must
                        # not keep the slot offline.
                        if area != "temporary" or error.errno != errno.ENOTEMPTY:
                            raise
                        seize(fd, name, entry)
                else:
                    os.unlink(name, dir_fd=fd)
        except FileNotFoundError:
            if area != "temporary":
                raise
    return moved


def purge(fd, owners, mount, area):
    while clean(fd, owners, mount, area):
        pass


def renew(path, uid, gid):
    """A new inode: ACLs, attributes and flags the account set on its home do not carry over."""
    parent = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fresh = path.name + ".new"
        try:
            os.rmdir(fresh, dir_fd=parent)  # left by an interrupted reset
        except FileNotFoundError:
            pass
        os.mkdir(fresh, 0o700, dir_fd=parent)
        os.chown(fresh, uid, gid, dir_fd=parent, follow_symlinks=False)
        os.rename(fresh, path.name, src_dir_fd=parent, dst_dir_fd=parent)
    finally:
        os.close(parent)


def empty(path, uid, gid, owners):
    require(path in (HOME, RUNNER, *TEMP, *SHARED))
    for parent in path.parents:
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        # The account may hand its home to one of its own subordinate ids; it is replaced below either way.
        require(owned(info.st_uid, owners) if path == HOME else info.st_uid == 0)
        if path in (*TEMP, *SHARED):
            require(info.st_mode & stat.S_ISVTX)
            area = "temporary"
        else:
            require((path == HOME or info.st_gid == gid) and not os.path.ismount(path))
            parent = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                require(mount_id(fd) == mount_id(parent))
            finally:
                os.close(parent)
            if path == HOME:
                os.fchmod(fd, 0o700)
                area = "private"
            else:
                require(stat.S_IMODE(info.st_mode) == 0o1770)
                area = "runner"
        purge(fd, owners, mount_id(fd), area)
    finally:
        os.close(fd)
    if path == HOME:
        renew(path, uid, gid)


def remove_ipc(owners):
    # System accounts keep their System V objects across sessions; logind never removes them.
    for kind, column, flag in (("shm", "shmid", "-m"), ("sem", "semid", "-s"), ("msg", "msqid", "-q")):
        lines = (Path("/proc/sysvipc") / kind).read_text("ascii").splitlines()
        head = lines[0].split()
        for line in lines[1:]:
            fields = line.split()
            if any(owned(int(fields[head.index(key)]), owners) for key in ("uid", "cuid")):
                command("/usr/bin/ipcrm", flag, fields[head.index(column)])


def restart(uid, gid):
    # Without lingering logind stops a user manager that no session holds, and with it Docker during a job.
    # It plans nothing: every process and the home are gone again before the next registration.
    command("/usr/bin/loginctl", "enable-linger", ACCOUNT)
    command("/usr/bin/systemctl", "start", f"user@{uid}.service")
    # setpriv opens no login session, whose end would make logind tear the manager down.
    command("/usr/bin/setpriv", f"--reuid={uid}", f"--regid={gid}", "--clear-groups", "--",
            "/usr/bin/env", "-i", f"XDG_RUNTIME_DIR=/run/user/{uid}",
            "/usr/bin/systemctl", "--user", "start", "gh-runner-docker.service")


def reset(args):
    stage = "identity"
    try:
        uid, gid, owners = identity(args)
        stage = "processes"
        quiesce(uid, owners)
        unmount(owners)
        stage = "home"
        empty(HOME, uid, gid, owners)
        stage = "runner"
        empty(RUNNER, uid, gid, owners)
        stage = "temporary"
        for path in TEMP:
            empty(path, uid, gid, owners)
        for path in SHARED:
            if path.is_dir() and path.stat().st_mode & stat.S_IWOTH:
                empty(path, uid, gid, owners)
        stage = "ipc"
        remove_ipc(owners)
        stage = "handoff"
        HANDOFF.mkdir(mode=0o700, exist_ok=True)
        info = HANDOFF.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
        (HANDOFF / "jit").unlink(missing_ok=True)
        os.chown(HANDOFF, 0, gid)
        HANDOFF.chmod(0o710)
        stage = "docker"
        restart(uid, gid)
    except Exception:
        sys.exit("production_reset_" + stage)


if __name__ == "__main__":
    reset(sys.argv[1:])
