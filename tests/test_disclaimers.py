"""Mirror of the CI rule that every skill and pack carries the legal notice.

CI has failed on this before, on a commit where nobody had touched the file that
was missing it. Running the same check locally means a red build is caught before
the push, and the exclusion list is stated once, in one place.
"""

import os
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
NOTICE = "NOT A TITLE SEARCH"

# These two describe process, not department of records output, so the notice
# lives in the documents they produce rather than in the instruction file.
EXEMPT_SKILLS = {"intake-order", "report-portal-issue"}


class DisclaimerTests(unittest.TestCase):
    def test_every_skill_carries_the_notice(self):
        missing = []
        for skill in sorted((ROOT / "skills").glob("*/SKILL.md")):
            if skill.parent.name in EXEMPT_SKILLS:
                continue
            if NOTICE not in skill.read_text(encoding="utf-8"):
                missing.append(str(skill.relative_to(ROOT)))
        self.assertEqual(missing, [], "skills missing the pre-check notice")

    def test_every_pack_carries_the_notice(self):
        missing = []
        for pack in sorted((ROOT / "packs").rglob("PACK.md")):
            if NOTICE not in pack.read_text(encoding="utf-8"):
                missing.append(str(pack.relative_to(ROOT)))
        self.assertEqual(missing, [], "packs missing the pre-check notice")

    def test_the_public_page_states_the_limit(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn("not a title search", html.lower())


if __name__ == "__main__":
    unittest.main()
