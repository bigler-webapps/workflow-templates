from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ActionAdoptionTests(unittest.TestCase):
    def test_legacy_deploy_and_kuma_registration_are_retired(self):
        for path in (
            ".github/actions/deploy-app",
            ".github/actions/register-kuma-monitors",
            ".github/scripts/guarded_deploy.py",
        ):
            self.assertFalse((ROOT / path).exists(), path)

    def test_mui_licence_key_is_absent(self):
        key = b"VITE_APP_" + b"MUI_LICENSE_KEY"
        # Include new source files and leave out ignored local artifacts.
        files = subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT,
            encoding="utf-8",
        )
        for name in files.rstrip("\0").split("\0"):
            relative = Path(name)
            path = ROOT / relative
            if (
                name == "CHANGELOG.md"
                or relative.parts[:1] == ("work-orders",)
                or any(part in {".git", "__pycache__"} for part in relative.parts)
                or path.name.lower() == ".env"
                or path.name.lower().startswith(".env.")
                or path.is_symlink()
                or not path.is_file()
            ):
                continue
            content = path.read_bytes()
            for needle in (key, key.lower()):
                self.assertFalse(
                    needle in content, f"{relative} still names {needle.decode()}"
                )

    def test_restore_composites_are_retired(self):
        # WM-INF-234: manual restores run on ops (agent_apply restore verbs); no restore composite remains.
        for action in ("restore", "restore-source-export", "restore-dest-import"):
            self.assertFalse((ROOT / ".github/actions" / action).exists(), action)
        self.assertFalse((ROOT / ".github/workflows/restore-cross-server.yml").exists())

    def test_host_maintenance_composite_and_script_are_retired(self):
        # WM-INF-230: host maintenance is host-local (webapp-management role host_maintenance).
        action, script = "maintenance", "guarded_" + "maintenance"
        self.assertFalse((ROOT / ".github/actions" / action).exists())
        self.assertFalse((ROOT / ".github/scripts" / f"{script}.py").exists())
        needles = (f"actions/{action}", script)  # built here so this file does not match itself
        for path in (ROOT / ".github").rglob("*"):
            if path.is_file() and path.suffix in (".py", ".yml", ".yaml", ".md", ".sh"):
                text = path.read_text(encoding="utf-8", errors="ignore")
                for needle in needles:
                    self.assertNotIn(needle, text, f"{path} still references {needle}")


if __name__ == "__main__":
    unittest.main()
