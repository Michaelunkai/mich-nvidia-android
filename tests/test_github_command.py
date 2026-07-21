import json
import pathlib
import subprocess
import unittest


PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]


class GitHubCommandTests(unittest.TestCase):
    def test_public_owner_is_configured_without_credentials(self):
        config = json.loads((PROJECT_ROOT / "config" / "github-account.json").read_text(encoding="utf-8"))
        self.assertEqual(config, {"owner": "Michaelunkai"})
        source = (PROJECT_ROOT / "bin" / "codex-github").read_text(encoding="utf-8")
        self.assertNotIn("github_pat_", source)
        self.assertNotIn("ghp_", source)
        self.assertIn('"credentialsCopied": False', source)

    def test_public_profile_is_discoverable_without_the_pc(self):
        completed = subprocess.run(
            [str(PROJECT_ROOT / "bin" / "codex-github"), "profile"],
            text=True, capture_output=True, timeout=30, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr or completed.stdout)
        payload = json.loads(completed.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["owner"].casefold(), "Michaelunkai".casefold())
        self.assertEqual(payload["mode"], "public")


if __name__ == "__main__":
    unittest.main()
