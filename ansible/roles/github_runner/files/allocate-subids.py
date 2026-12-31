#!/usr/bin/python3
"""Reserve subordinate IDs for the local runner slot accounts using shadow-utils."""

import subprocess
import sys
from pathlib import Path


RANGE_SIZE = 65536
FIRST_ID = 100000
LAST_ID = 2**32 - 2


def read_ranges(path):
    for line in Path(path).read_text(encoding="ascii").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            owner, start, count = line.split(":")
            start, count = int(start), int(count)
            if start <= 0 or count <= 0 or start + count - 1 > LAST_ID:
                raise ValueError(f"Invalid subordinate ID range in {path}")
            yield owner, start, start + count - 1


def reservation(path, account, uid, primary_ids):
    """Return a new interval, or None for a valid existing reservation."""
    aliases = {account, str(uid)}
    own, reserved = [], [(value, value) for value in primary_ids]
    for owner, first, last in read_ranges(path):
        (own if owner in aliases else reserved).append((first, last))
    if own:
        for first, last in own:
            if any(start <= last and end >= first for start, end in reserved):
                raise ValueError(f"Overlapping subordinate IDs in {path} for {account}")
            reserved.append((first, last))
        if not any(last - first + 1 >= RANGE_SIZE for first, last in own):
            raise ValueError(f"{account} needs a contiguous 65536-ID range in {path}")
        return None

    first = FIRST_ID
    for start, end in sorted(reserved):
        if start >= first + RANGE_SIZE:
            break
        first = max(first, end + 1)
    last = first + RANGE_SIZE - 1
    if last > LAST_ID:
        raise ValueError(f"No subordinate ID range available in {path} for {account}")
    return f"{first}-{last}"


def configure(slots):
    import fcntl
    import grp
    import pwd

    if any(slot not in "123456" or len(slot) != 1 for slot in slots):
        raise ValueError("Unsupported runner slot")
    primary_uids = [entry.pw_uid for entry in pwd.getpwall()]
    primary_gids = [entry.gr_gid for entry in grp.getgrall()]
    with open("/run/lock/gh-runner-subids.lock", "a", encoding="ascii") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for slot in slots:
            account = f"gh-runner-slot{slot}"
            uid = pwd.getpwnam(account).pw_uid
            command = ["/usr/sbin/usermod"]
            for path, option, primary in (
                ("/etc/subuid", "--add-subuids", primary_uids),
                ("/etc/subgid", "--add-subgids", primary_gids),
            ):
                interval = reservation(path, account, uid, primary)
                if interval:
                    command.extend((option, interval))
            if len(command) > 1:
                subprocess.run([*command, account], check=True)
                print(f"allocated subordinate IDs for {account}")


if __name__ == "__main__":
    configure(sys.argv[1:])
