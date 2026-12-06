"""Regression tests for the staging health probe's isolated tailnet identity."""

from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = ROOT / ".github/workflows/staging-health.yml"
WORKFLOW = WORKFLOW_PATH.read_text(encoding="utf-8")
PARSED = yaml.safe_load(WORKFLOW)
TRIGGERS = PARSED.get("on", PARSED.get(True, {}))
PROBE_JOB = PARSED["jobs"]["probe"]
STEPS = PROBE_JOB["steps"]


def named_step(name):
    for step in STEPS:
        if step.get("name") == name:
            return step
    raise AssertionError(f"missing workflow step: {name}")


class StagingHealthProbeTests(unittest.TestCase):
    def test_credentials_are_health_only_and_environment_is_not_used(self):
        self.assertNotIn("environment", PROBE_JOB)
        self.assertEqual(
            set(TRIGGERS["workflow_call"]["secrets"]),
            {"ts_health_oauth_client_id", "ts_health_oauth_secret"},
        )
        connect = named_step("Ensure tailnet (reuse warm daemon; join only if down)")
        self.assertEqual(connect["with"]["ts_tag"], "tag:ci-health")
        self.assertEqual(
            connect["with"]["ts_oauth_client_id"],
            "${{ secrets.ts_health_oauth_client_id }}",
        )
        self.assertEqual(
            connect["with"]["ts_oauth_secret"],
            "${{ secrets.ts_health_oauth_secret }}",
        )
        # tailnet-connect's public input names remain ts_oauth_client_id and
        # ts_oauth_secret; the forbidden values are the old secret references.
        for forbidden in (
            "tag:ci-deploy",
            "${{ secrets.ts_oauth_client_id }}",
            "${{ secrets.ts_oauth_secret }}",
            "TS_OAUTH",
        ):
            self.assertNotIn(forbidden, WORKFLOW)

    def test_probe_uses_tailnet_ipv4_without_ssh(self):
        run_bodies = [step.get("run", "") for step in STEPS]
        for body in run_bodies:
            for line in body.splitlines():
                tokens = line.strip().split()
                self.assertFalse(tokens and tokens[0] == "ssh", f"SSH command found: {line}")
            self.assertNotIn("-o StrictHostKeyChecking", body)
            self.assertNotIn("${{", body)
        self.assertNotIn("Pre-flight SSH check", [step.get("name") for step in STEPS])
        probe = named_step("Probe /api/healthz via Tailnet")
        self.assertIn('curl -s -k --max-time 15 -w \'\\n%{http_code}\'', probe["run"])
        self.assertIn('--resolve "${DOMAIN}:443:${TS_IP}"', probe["run"])
        self.assertIn('"https://${DOMAIN}${HEALTH_PATH}"', probe["run"])
        self.assertIn("Resolve staging TAILNET HOST NAME", [step.get("name") for step in STEPS])
        self.assertIn("Resolve staging tailnet IPv4", [step.get("name") for step in STEPS])

    def test_credentials_gate_the_probe_and_a_skip_is_loud(self):
        mapping = named_step("Map Tailscale credentials")
        self.assertEqual(mapping["env"]["TS_ID"], "${{ secrets.ts_health_oauth_client_id }}")
        self.assertEqual(mapping["env"]["TS_SECRET"], "${{ secrets.ts_health_oauth_secret }}")
        self.assertIn('echo "HAS_TS=true" >> "$GITHUB_ENV"', mapping["run"])
        self.assertIn('echo "HAS_TS=false" >> "$GITHUB_ENV"', mapping["run"])
        skip = named_step("Skip — no Tailscale credentials")
        self.assertEqual(skip["if"], "env.HAS_TS != 'true'")
        # A skipped gate must show up as an annotation, not only as log text.
        self.assertIn("::warning", skip["run"])
        for name in ("Resolve staging tailnet IPv4", "Probe /api/healthz via Tailnet"):
            self.assertEqual(named_step(name)["if"], "env.HAS_TS == 'true'")

    def test_the_probe_always_runs_on_a_github_hosted_runner(self):
        self.assertEqual(PROBE_JOB["runs-on"], "ubuntu-latest")
        self.assertIn("deprecated and ignored", TRIGGERS["workflow_call"]["inputs"]["runs-on"]["description"].lower())

    @unittest.skipUnless(shutil.which("bash"), "bash is not available")
    def test_tailnet_ipv4_step_validates_and_exports_the_address(self):
        body = named_step("Resolve staging tailnet IPv4")["run"].replace("\r\n", "\n")

        def run(stub_output):
            tmp = Path(tempfile.mkdtemp(prefix="wft-ci44-"))
            self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
            (tmp / "tailscale").write_bytes(
                (
                    "#!/usr/bin/env bash\n"
                    "printf '%s\\n' \"$*\" >> \"$TS_ARGS_LOG\"\n"
                    "printf '%s\\n' '" + stub_output + "'\n"
                ).encode("utf-8")
            )
            (tmp / "tailscale").chmod(0o755)
            (tmp / "sleep").write_bytes(b"#!/usr/bin/env bash\nexit 0\n")
            (tmp / "sleep").chmod(0o755)
            env_file = tmp / "github_env"
            env_file.write_text("", encoding="utf-8")
            env = dict(os.environ, PATH=f"{tmp}{os.pathsep}{os.environ.get('PATH', '')}",
                       GITHUB_ENV=str(env_file), TS_HOST="staging.tail990d7f.ts.net",
                       TS_ARGS_LOG=str(tmp / "tailscale_args"))
            # stdin, not `-c`: a bare `bash` can resolve to WSL on Windows, which mangles quoted -c arguments.
            proc = subprocess.run([shutil.which("bash"), "-s"], input=body.encode("utf-8"), env=env, capture_output=True, timeout=60)
            args = (tmp / "tailscale_args").read_text(encoding="utf-8").splitlines()
            self.assertTrue(args)
            self.assertTrue(
                all(a == "ip -4 staging.tail990d7f.ts.net" for a in args), args
            )
            return proc.returncode, env_file.read_text(encoding="utf-8")

        code, exported = run("100.75.185.25")
        self.assertEqual(code, 0)
        self.assertIn("TS_IP=100.75.185.25", exported)
        code, exported = run("not-an-ip; rm -rf /")
        self.assertNotEqual(code, 0)
        self.assertNotIn("TS_IP=", exported)
        code, exported = run("")
        self.assertNotEqual(code, 0)
        self.assertNotIn("TS_IP=", exported)

    def test_caller_compatibility_inputs_remain(self):
        inputs = TRIGGERS["workflow_call"]["inputs"]
        self.assertIn("ssh_user", inputs)
        self.assertIn("ssh_host", inputs)
        self.assertIn("deprecated and ignored", inputs["ssh_user"]["description"].lower())

    @unittest.skipUnless(shutil.which("bash"), "bash is not available")
    def test_probe_retry_loop_accepts_only_http_200_ok(self):
        probe_body = named_step("Probe /api/healthz via Tailnet")["run"]
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            curl = temp / "curl"
            curl.write_text(
                "#!/usr/bin/env bash\n"
                "printf '%s\\n' \"$*\" >> \"$CURL_LOG\"\n"
                "case \"$CURL_MODE\" in\n"
                "  healthy) printf '{\"status\":\"ok\"}\\n200' ;;\n"
                "  degraded) printf '{\"status\":\"degraded\"}\\n200' ;;\n"
                "  unavailable) printf '{\"status\":\"down\"}\\n503' ;;\n"
                "esac\n",
                encoding="utf-8",
            )
            curl.chmod(0o755)
            sleep = temp / "sleep"
            sleep.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            sleep.chmod(0o755)
            jq = temp / "jq"
            jq.write_text(
                "#!/usr/bin/env bash\n"
                "if [[ \"$1\" == \"-r\" ]]; then\n"
                "  python3 -c 'import json,sys; print(json.load(sys.stdin).get(" 
                "\"status\", \"\"))'\n"
                "else\n"
                "  cat\n"
                "fi\n",
                encoding="utf-8",
            )
            jq.chmod(0o755)

            for mode, expected in (("healthy", 0), ("degraded", 1), ("unavailable", 1)):
                log = temp / f"{mode}.log"
                env = os.environ.copy()
                env.update(
                    {
                        "PATH": f"{temp}{os.pathsep}{env.get('PATH', '')}",
                        "CURL_MODE": mode,
                        "CURL_LOG": str(log),
                        "DOMAIN": "staging.example.test",
                        "HEALTH_PATH": "/api/healthz",
                        "TS_HOST": "stage.tail990d7f.ts.net",
                        "TS_IP": "100.64.10.20",
                        "MAX_RETRIES": "2",
                        "RETRY_INTERVAL": "0",
                        "GITHUB_ENV": str(temp / f"{mode}.env"),
                    }
                )
                result = subprocess.run(
                    [shutil.which("bash"), "-c", probe_body],
                    env=env,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                calls = log.read_text(encoding="utf-8").splitlines()
                self.assertEqual(len(calls), 1 if mode == "healthy" else 2)
                self.assertTrue(
                    all(
                        "--resolve staging.example.test:443:100.64.10.20" in call
                        for call in calls
                    ),
                    calls,
                )


if __name__ == "__main__":
    unittest.main()
