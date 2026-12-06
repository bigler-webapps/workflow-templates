"""Check credential transport to remote restic and restore scripts."""

import os
import re
import shutil
import subprocess

import pytest

from test_restic_floor_actions import actions, run_block


CASES = [
    ("backup", "backup.py", ("RESTIC_PASSWORD", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")),
    ("backup", "verify_backup.py", ("RESTIC_PASSWORD", "B2_KEY_ID", "B2_APP_KEY")),
    ("backup", "SYNC COMPLETED SUCCESSFULLY", ("RESTIC_PASSWORD", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")),
    ("restic-check-local", "restic check --read-data", ("RESTIC_PASSWORD",)),
    ("restore", "restore.py", ("RESTIC_PASSWORD", "B2_KEY_ID", "B2_APP_KEY")),
    ("restore-dest-import", "openssl enc -d", ("ENC_PASS",)),
]
SECRET_NAMES = ("RESTIC_PASSWORD", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "B2_KEY_ID", "B2_APP_KEY", "ENC_PASS", "PASSPHRASE")


@pytest.mark.parametrize(("action", "marker", "names"), CASES)
def test_ssh_receives_credentials_only_on_stdin(action, marker, names):
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash unavailable")
    block = next(run_block(step) for step in actions()[action]
                 if "      run: |" in step and marker in step and "{ printf 'export " in step)
    match = re.search(r"(?ms)^\{ printf .*?^\} \| ssh .*?bash -s\"", block)
    assert match, action
    pipeline = match.group()
    values = {name: "synthetic ' $() \\ value " + name for name in SECRET_NAMES}
    values["PASSPHRASE"] = values["ENC_PASS"]
    env = dict(os.environ, **values)
    for name in re.findall(r'\$\{?([A-Z][A-Z0-9_]+)', pipeline):
        env.setdefault(name, "test-value")
    script = r'''
set -uo pipefail
ssh() {
  for arg in "$@"; do
    for name in RESTIC_PASSWORD AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY B2_KEY_ID B2_APP_KEY ENC_PASS PASSPHRASE; do
      [[ "$arg" != *"${!name}"* && "$arg" != *"$name="* ]] || return 10
    done
  done
  IFS= read -r preamble || return 11
  eval "$preamble"
  for name in $EXPECTED_NAMES; do
    expected="EXPECTED_$name"
    [[ "${!name}" == "${!expected}" ]] || return 12
    export -p | grep -q "declare -x $name=" || return 13
  done
  body=$(cat)
  [[ "$body" == *"$EXPECTED_MARKER"* ]] || return 14
}
''' + pipeline
    env["EXPECTED_NAMES"] = " ".join(names)
    env["EXPECTED_MARKER"] = marker
    env.update({"EXPECTED_" + name: values[name] for name in names})
    result = subprocess.run([bash, "-c", script], env=env, capture_output=True, text=True)
    if result.returncode == 0xC0000142 or "Windows Subsystem for Linux has no installed distributions" in result.stderr:
        pytest.skip("bash requires an operational WSL distribution")
    assert result.returncode == 0, result.stderr


def test_backup_tee_pipeline_reports_the_ssh_exit_code():
    step = next(run_block(s) for s in actions()["backup"]
                if "      run: |" in s and "backup.py" in s and "tee " in s)
    assert "RC=${PIPESTATUS[1]}" in step
    assert "PIPESTATUS[0]" not in step


def test_runner_only_actions_do_not_invoke_ssh():
    for name in ("restic-init", "restore-source-export", "restic-check-b2"):
        for step in actions()[name]:
            if "      run: |" in step:
                assert not re.search(r"(?m)^\s*ssh\s", run_block(step)), name
