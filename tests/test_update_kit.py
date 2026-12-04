"""Tests for scripts/update_kit.py — no-git install that preserves user state."""

import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import update_kit as uk  # noqa: E402


def build_zip(path: str, files: dict[str, str], root_folder: str = "Title-Agent-Kit-1.0.0") -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in files.items():
            archive.writestr(f"{root_folder}/{name}", content)


class VersionTests(unittest.TestCase):
    def test_parse_version_orders_correctly(self):
        self.assertGreater(uk.parse_version("v1.2.0"), uk.parse_version("1.1.9"))
        self.assertEqual(uk.parse_version("v1.0.0"), (1, 0, 0))
        self.assertEqual(uk.parse_version(None), (0, 0, 0))


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tak-update-")
        os.makedirs(os.path.join(self.tmp, "config"), exist_ok=True)
        with open(os.path.join(self.tmp, "config", "workspace.local.json"), "w", encoding="utf-8") as handle:
            json.dump({"config_version": 1, "versions": {"kit_version": "0.9.0",
                                                        "maillayer_version": "0.9.0",
                                                        "last_update_check_utc": None},
                       "shop": {"company_name": "My Shop"}}, handle)
        os.makedirs(os.path.join(self.tmp, "orders", "T-1"), exist_ok=True)
        with open(os.path.join(self.tmp, "orders", "T-1", "order_state.json"), "w", encoding="utf-8") as handle:
            json.dump({"order_key": "T-1"}, handle)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_install_unpacks_app_and_preserves_user_state(self):
        zip_path = os.path.join(self.tmp, "kit.zip")
        build_zip(zip_path, {
            "skills/onboard-shop/SKILL.md": "# skill",
            "vendor/maillayer.js": "/* @version 1.4.2 */",
            "AGENTS.md": "# agents",
            "config/workspace.local.json": '{"hostile": true}',
        })
        result = uk.install_from_zip(self.tmp, zip_path, "v1.0.0")

        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "app", "AGENTS.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "app", "skills", "onboard-shop", "SKILL.md")))
        # The release tried to ship config/; it must be ignored.
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "app", "config")))
        with open(os.path.join(self.tmp, "config", "workspace.local.json"), encoding="utf-8") as handle:
            config = json.load(handle)
        self.assertEqual(config["shop"]["company_name"], "My Shop")
        self.assertEqual(config["versions"]["kit_version"], "v1.0.0")
        self.assertEqual(config["versions"]["maillayer_version"], "1.4.2")
        self.assertEqual(result["maillayer_version"], "1.4.2")
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "orders", "T-1", "order_state.json")))

    def test_unsafe_path_is_refused(self):
        zip_path = os.path.join(self.tmp, "evil.zip")
        with zipfile.ZipFile(zip_path, "w") as archive:
            archive.writestr("../../etc/passwd", "nope")
        with self.assertRaises(SystemExit):
            uk.install_from_zip(self.tmp, zip_path, "v1.0.0")

    def test_symlink_entry_is_refused(self):
        zip_path = os.path.join(self.tmp, "link.zip")
        with zipfile.ZipFile(zip_path, "w") as archive:
            info = zipfile.ZipInfo("app/link")
            info.external_attr = 0o120777 << 16
            archive.writestr(info, "/etc/passwd")
        with self.assertRaises(SystemExit):
            uk.install_from_zip(self.tmp, zip_path, "v1.0.0")


if __name__ == "__main__":
    unittest.main()
