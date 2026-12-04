"""The release zip must contain the kit and nothing else.

These tests cover both halves of the gate: the check itself (does it catch a stray
file?) and the repository (does `git archive` actually produce a clean kit?).
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_release_archive as gate  # noqa: E402


def clean_names():
    """Minimal archive that satisfies INTENDED_TOP_LEVEL and REQUIRED_FILES."""
    return [entry + "/" if "." not in entry else entry for entry in gate.INTENDED_TOP_LEVEL] + list(
        gate.REQUIRED_FILES
    )


class ArchiveGateTests(unittest.TestCase):
    def test_the_clean_archive_passes(self):
        self.assertEqual(gate.check(clean_names()), [])

    def test_a_stray_root_markdown_file_fails(self):
        names = clean_names() + ["chat-architectural-review-2026-12-04.md"]
        problems = gate.check(names)
        self.assertTrue(any("chat-architectural-review" in p for p in problems), problems)

    def test_an_unknown_root_directory_fails(self):
        names = clean_names() + ["scratch/notes.txt"]
        problems = gate.check(names)
        self.assertTrue(any("unexpected top-level entry 'scratch'" in p for p in problems), problems)

    def test_an_unknown_root_file_fails(self):
        names = clean_names() + ["defect_builder.html"]
        problems = gate.check(names)
        self.assertTrue(any("'defect_builder.html'" in p for p in problems), problems)

    def test_private_and_scratch_paths_fail_anywhere_in_the_tree(self):
        for bad in ("orders/acme/order.json", "config/workspace.local.json",
                    "skills/onboard-shop/chat-export.md", "scripts/__pycache__/x.pyc",
                    "packs/mn/.DS_Store"):
            problems = gate.check(clean_names() + [bad])
            self.assertTrue(problems, f"{bad} was accepted")

    def test_a_missing_required_file_fails(self):
        names = [n for n in clean_names() if n != "skills/onboard-shop/SKILL.md"]
        problems = gate.check(names)
        self.assertTrue(any("skills/onboard-shop/SKILL.md" in p for p in problems), problems)

    def test_a_dropped_kit_directory_fails(self):
        names = [n for n in clean_names() if not n.startswith("vendor/")]
        problems = gate.check(names)
        self.assertTrue(any("'vendor'" in p and "missing" in p for p in problems), problems)


@unittest.skipUnless(shutil.which("git") and os.path.isdir(os.path.join(ROOT, ".git")),
                     "needs a git checkout to build the archive")
class RealArchiveTests(unittest.TestCase):
    """`git archive` plus .gitattributes is what the release actually publishes."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.zip_path = os.path.join(cls.tmp, "Title-Agent-Kit.zip")
        subprocess.run(
            ["git", "archive", "--format=zip", "--prefix=", "-o", cls.zip_path, "HEAD"],
            cwd=ROOT, check=True, capture_output=True,
        )
        with zipfile.ZipFile(cls.zip_path) as archive:
            cls.names = archive.namelist()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_the_archive_the_release_would_publish_is_clean(self):
        self.assertEqual(gate.check_zip(__import__("pathlib").Path(self.zip_path)), [])
        self.assertEqual(gate.top_level(self.names), set(gate.INTENDED_TOP_LEVEL))

    def test_the_install_targets_are_at_the_archive_root(self):
        for required in ("AGENTS.md", "skills/onboard-shop/SKILL.md", "scripts/validate.py"):
            self.assertIn(required, self.names)

    def test_scratch_and_private_files_are_absent(self):
        self.assertEqual([n for n in self.names if n.startswith("chat-")], [])
        self.assertEqual([n for n in self.names if n.startswith(("orders/", ".github/"))], [])
        self.assertNotIn("config/workspace.local.json", self.names)

    def test_repo_only_files_are_absent(self):
        """Development and Pages files stay in the repo; the kit does not ship them."""
        for name in ("llms.txt", "robots.txt", "sitemap.xml", "defect_builder.html",
                     ".gitignore", ".gitattributes", "tests/test_site.py"):
            self.assertNotIn(name, self.names)

    def test_the_coverage_tooling_has_the_page_it_writes(self):
        """promote_coverage.py renders into index.html, so the kit must carry it."""
        self.assertIn("index.html", self.names)
        self.assertIn("scripts/build_coverage.py", self.names)

    def test_root_only_exclusions_did_not_drop_kit_files_with_the_same_name(self):
        """An unanchored `defect_builder.html export-ignore` silently removed
        templates/defect_builder.html, which validate.py requires."""
        self.assertIn("templates/defect_builder.html", self.names)
        self.assertNotIn("defect_builder.html", self.names)

    def test_the_extracted_kit_passes_its_own_validator(self):
        target = os.path.join(self.tmp, "kit")
        with zipfile.ZipFile(self.zip_path) as archive:
            archive.extractall(target)
        result = subprocess.run([sys.executable, "scripts/validate.py"], cwd=target,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("valid", result.stdout.lower())


if __name__ == "__main__":
    unittest.main()
