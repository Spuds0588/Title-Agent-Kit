"""Tests for the published GitHub Pages site.

The landing page is the project's front door, so its SEO/AEO metadata, author
credit, links and the Pages build wiring are checked here rather than by hand.
No dependencies: HTML is read as text and the JSON-LD block is parsed as JSON.
"""

import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "index.html")
LLMS = os.path.join(ROOT, "llms.txt")
PAGES = os.path.join(ROOT, ".github", "workflows", "pages.yml")

LINKEDIN = "https://www.linkedin.com/in/coreytburns/"
GITHUB_REPO = "https://github.com/Spuds0588/Title-Agent-Kit"
ASSET_URL = GITHUB_REPO + "/releases/latest/download/Title-Agent-Kit.zip"


def read(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


class SiteTests(unittest.TestCase):
    def setUp(self):
        self.html = read(INDEX)

    def test_structured_data_parses_and_credits_the_author(self):
        blocks = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', self.html, re.S)
        self.assertTrue(blocks, "no JSON-LD block")
        graph = []
        for block in blocks:
            data = json.loads(block)  # raises if the metadata is malformed
            graph.extend(data.get("@graph", [data]))
        types = {node.get("@type"): node for node in graph}

        app = types.get("SoftwareApplication")
        self.assertIsNotNone(app, sorted(types))
        self.assertEqual(app["offers"]["price"], "0")
        self.assertEqual(app["applicationCategory"], "BusinessApplication")
        self.assertEqual(app["author"]["@id"], "https://spuds0588.github.io/Title-Agent-Kit/#corey")

        person = types.get("Person")
        self.assertEqual(person["name"], "Corey Burns")
        self.assertIn(LINKEDIN, person["sameAs"])
        self.assertIn("https://github.com/Spuds0588", person["sameAs"])

        # The page is deliberately minimal: structured data may only describe what
        # the page actually shows, so no FAQ or HowTo blocks with hidden content.
        self.assertNotIn("FAQPage", types)
        self.assertNotIn("HowTo", types)
        self.assertEqual(app["downloadUrl"],
                         "https://github.com/Spuds0588/Title-Agent-Kit/releases/latest")

    def test_required_seo_metadata(self):
        for pattern in (
            r"<title>[^<]{20,}</title>",
            r'<meta name="description" content="[^"]{80,}"',
            r'<link rel="canonical" href="https://spuds0588\.github\.io/Title-Agent-Kit/"',
            r'<meta property="og:title"',
            r'<meta property="og:description"',
            r'<meta property="og:url"',
            r'<meta name="twitter:card"',
            r'<meta name="robots" content="index',
            r'<html lang="en">',
            r'<meta name="author" content="Corey Burns"',
        ):
            self.assertRegex(self.html, pattern)

    def test_the_only_install_step_is_a_prompt_that_fetches_the_release(self):
        prompt = re.search(
            r'<pre class="code" id="setup-prompt">(.*?)</pre>', self.html, re.S)
        self.assertIsNotNone(prompt, "the setup prompt is missing")
        text = prompt.group(1)
        self.assertIn(ASSET_URL, text)
        self.assertIn("unzip", text)
        self.assertIn("~/TitleAgentKit", text)
        self.assertIn("skills/onboard-shop/SKILL.md", text)
        # No manual download instructions: the agent does the install.
        self.assertNotIn("Download ZIP", self.html)
        self.assertNotIn("setup-prompt-2", self.html)

    def test_release_copy_matches_everywhere(self):
        """The page, llms.txt and the README must name the same working URL, and the
        workflow that makes it exist must build a root-level zip."""
        self.assertIn(ASSET_URL, self.html)
        self.assertIn(ASSET_URL, read(LLMS))
        self.assertIn(ASSET_URL, read(os.path.join(ROOT, "README.md")))
        workflow = read(os.path.join(ROOT, ".github", "workflows", "release.yml"))
        self.assertIn("tags: [\"v*\"]", workflow)
        self.assertIn("git archive --format=zip --prefix='' -o dist/Title-Agent-Kit.zip", workflow)
        self.assertIn("AGENTS.md", workflow)
        self.assertIn("gh release create", workflow)
        for path in ("index.html", "llms.txt", "README.md"):
            text = read(os.path.join(ROOT, path))
            self.assertNotIn("releases/latest and unzip", text, f"stale wording in {path}")

    def test_page_stays_minimal(self):
        self.assertNotIn("<details", self.html, "no FAQ accordions")
        self.assertLess(len(re.findall(r"<section", self.html)), 4, "too many sections")
        self.assertLess(len(self.html), 30000, "the page should stay small")

    def test_author_credit_and_links(self):
        self.assertEqual(len(re.findall(r"<h1", self.html)), 1, "exactly one h1")
        self.assertIn("Built and maintained by <strong>Corey Burns</strong>", self.html)
        self.assertIn(LINKEDIN, self.html)
        self.assertIn(GITHUB_REPO, self.html)
        self.assertIn('rel="me author"', self.html)

    def test_internal_anchors_resolve(self):
        ids = set(re.findall(r'\sid="([^"]+)"', self.html))
        for target in re.findall(r'href="#([^"]+)"', self.html):
            self.assertIn(target, ids, f"dead anchor #{target}")

    def test_no_third_party_scripts_or_fonts(self):
        self.assertNotRegex(self.html, r"<script[^>]+src=")
        self.assertNotRegex(self.html, r"https?://fonts\.")
        self.assertNotIn("<iframe", self.html)

    def test_llms_txt_names_the_author_and_the_limits(self):
        text = read(LLMS)
        self.assertIn("Corey Burns", text)
        self.assertIn(LINKEDIN, text)
        self.assertIn(GITHUB_REPO, text)
        self.assertIn("not a title search", text.lower())

    def test_pages_workflow_publishes_page_builder_and_metadata(self):
        workflow = read(PAGES)
        self.assertIn("cp index.html _site/index.html", workflow)
        self.assertIn("cp templates/defect_builder.html _site/defect_builder.html", workflow)
        for name in ("llms.txt", "robots.txt", "sitemap.xml"):
            self.assertIn(f"cp {name} _site/{name}", workflow)
        self.assertIn("coreytburns", workflow)

    def test_root_builder_bridge_targets_the_real_template(self):
        """Pages serves this repository's root, where the builder lives under
        templates/. The root file must forward, hash included, instead of
        pretending to be the builder."""
        bridge = read(os.path.join(ROOT, "defect_builder.html"))
        self.assertIn('location.replace("templates/defect_builder.html" + (location.hash || ""))', bridge)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "templates", "defect_builder.html")))
        self.assertIn("../vendor/maillayer.js", read(os.path.join(ROOT, "templates", "defect_builder.html")))

    def test_default_config_points_at_the_published_builder(self):
        config = json.loads(read(os.path.join(ROOT, "config", "workspace.default.json")))
        self.assertTrue(
            config["email"]["defect_builder_url"].endswith("/defect_builder.html"),
            config["email"]["defect_builder_url"],
        )

    def test_legacy_builder_links_are_forwarded(self):
        """Installs configured with the old root URL must still open the builder."""
        self.assertIn('location.replace("defect_builder.html" + location.hash)', self.html)


if __name__ == "__main__":
    unittest.main()
