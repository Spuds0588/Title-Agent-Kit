#!/usr/bin/env python3
"""Coverage is data, not prose.

These tests guard the pipeline that makes a new recording become supported
coverage by dropping in one file:

- one data file lists every county and site, and agrees with the runner registry
- the published table, the coverage doc and the recording guide are regenerated
  from it (regeneration is stable)
- a valid trace flips a site to `recorded` through `scripts/ingest_recording.py`
  alone, and a malformed trace is refused with a message naming the problem
- synthetic fixtures never reach the published page
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import build_coverage  # noqa: E402


def read(path):
    with open(os.path.join(ROOT, path), "r", encoding="utf-8") as handle:
        return handle.read()


def load_json_file(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def run(*args, cwd=ROOT):
    return subprocess.run([sys.executable, *args], cwd=cwd, capture_output=True, text=True)


def digest(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


class CoverageDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(read(os.path.join("packs", "mn", "coverage.json")))
        cls.registry = json.loads(read(os.path.join("packs", "mn", "counties.json")))

    def test_every_county_is_listed_once(self):
        names = [county["name"] for county in self.data["counties"]]
        self.assertEqual(len(names), 87)
        self.assertEqual(sorted(names), sorted(c["name"] for c in self.registry["counties"]))
        self.assertEqual(len(names), len(set(names)), "duplicate county in coverage.json")

    def test_statuses_are_known_and_agree_with_the_runner_registry(self):
        allowed = {"automated", "recorded", "needs_recording", "manual"}
        expected_tier = {"automated": "automated", "recorded": "recipe_unverified",
                         "needs_recording": "recipe_unverified", "manual": "manual"}
        registry = {county["name"]: county for county in self.registry["counties"]}
        for entry in self.data["counties"]:
            self.assertIn(entry["status"], allowed, entry["name"])
            self.assertEqual(registry[entry["name"]]["tier"], expected_tier[entry["status"]],
                             entry["name"])
        for site in self.data["sites"] + self.data["fixtures"]:
            self.assertIn(site["status"], allowed, site["id"])
            self.assertTrue(site["recorder_entry"].startswith("https://"), site["id"])

    def test_fixture_is_clearly_marked_synthetic_and_lives_outside_committed_data(self):
        self.assertEqual(self.data["fixtures"], [],
                         "synthetic sites must not live in the committed coverage data")
        fixture = json.loads(read(os.path.join("tests", "fixtures", "coverage_synthetic.json")))
        self.assertTrue(fixture.get("synthetic"), fixture["id"])
        self.assertIn("Synthetic", fixture["label"])
        self.assertNotIn(fixture["label"], [c["name"] for c in self.data["counties"]])
        self.assertNotIn(fixture["label"], [s["label"] for s in self.data["sites"]])
        self.assertEqual(fixture["recorder_entry"], "https://example.gov/synthetic")


class RegenerationTest(unittest.TestCase):
    def test_committed_outputs_match_the_data_file(self):
        outputs = build_coverage.build(ROOT)
        for relative, content in outputs.items():
            self.assertEqual(read(relative), content,
                             f"{relative} is out of date; run scripts/build_coverage.py")

    def test_check_mode_passes_and_is_stable(self):
        first = run("scripts/build_coverage.py", "--check")
        second = run("scripts/build_coverage.py", "--check")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(first.stdout, second.stdout)

    def test_check_mode_catches_hand_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(os.path.join(ROOT, "packs"), os.path.join(tmp, "packs"))
            shutil.copy(os.path.join(ROOT, "index.html"), tmp)
            page = os.path.join(tmp, "index.html")
            with open(page, "w", encoding="utf-8") as handle:
                handle.write(read("index.html").replace("Manual card", "Probably fine", 1))
            result = run("scripts/build_coverage.py", "--check", "--root", tmp)
            self.assertEqual(result.returncode, 1)
            self.assertIn("STALE", result.stderr)

    def test_index_rows_are_generated_and_carry_the_honest_wording(self):
        rows = build_coverage.render_index_rows(self.data_with_fixture())
        self.assertIn("Ramsey County (Beacon)", rows)
        self.assertIn("Needs a recording", rows)
        manual = sum(1 for county in self.data_with_fixture()["counties"]
                     if county["status"] == "manual")
        self.assertIn(f"Other {manual} Minnesota counties", rows)
        self.assertIn("pill-manual", rows)
        # The page may only claim automation for sites the data file marks automated.
        automated = sum(1 for s in build_coverage.public_sites(self.data_with_fixture())
                        if s["status"] == "automated")
        self.assertEqual(rows.count("pill-ok"), automated)

    def test_committed_coverage_data_has_no_synthetic_site(self):
        text = read(os.path.join("packs", "mn", "coverage.json"))
        self.assertNotIn("Synthetic Demo County", text)
        self.assertNotIn("example.gov", text)
        self.assertNotIn("synthetic", text.lower())

    def test_synthetic_fixture_never_appears_in_published_outputs(self):
        outputs = build_coverage.build(ROOT)
        for relative, content in outputs.items():
            self.assertNotIn("Synthetic Demo County", content, relative)
            self.assertNotIn("example.gov", content, relative)
        self.assertNotIn("Synthetic Demo County", read("index.html"))

    @staticmethod
    def data_with_fixture():
        data = json.loads(read(os.path.join("packs", "mn", "coverage.json")))
        fixture = json.loads(read(os.path.join("tests", "fixtures", "coverage_synthetic.json")))
        data["sites"] = data["sites"] + [fixture]
        return data


class RecordingGuideTest(unittest.TestCase):
    def test_guide_covers_every_site_waiting_on_a_recording(self):
        data = json.loads(read(os.path.join("packs", "mn", "coverage.json")))
        guide = read(os.path.join("extension", "RECORDING_GUIDE.md"))
        pending = [site for site in data["sites"] if site["status"] == "needs_recording"]
        # The pending set is deliberate: the metro stragglers, MCRO, and the batch added
        # for the state push. A change here means the owner list changed.
        self.assertEqual(len(pending), 10, "the pending set changed; update the owner list")
        for site in pending:
            self.assertIn(site["label"], guide)
            self.assertIn(site["recorder_entry"], guide)
            self.assertIn(site["landmark"], guide)
            for step in site["guide_steps"]:
                self.assertIn(step, guide)
        self.assertIn("scripts/ingest_recording.py", guide)
        self.assertIn("What a good trace looks like", guide)
        self.assertIn("What a bad trace looks like", guide)


class IngestTest(unittest.TestCase):
    """Runs the real CLI against a temporary copy of the kit."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        shutil.copytree(os.path.join(ROOT, "packs"), os.path.join(self.root, "packs"))
        shutil.copy(os.path.join(ROOT, "index.html"), self.root)
        self.trace = os.path.join(ROOT, "tests", "fixtures", "trace_synthetic_county.json")
        # The fixture site is injected into the temp copy only.
        path = os.path.join(self.root, "packs", "mn", "coverage.json")
        data = load_json_file(path)
        fixture = load_json_file(os.path.join(ROOT, "tests", "fixtures", "coverage_synthetic.json"))
        data["fixtures"] = [fixture]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")

    def tearDown(self):
        self.tmp.cleanup()

    def ingest(self, trace_path, *extra):
        return run("scripts/ingest_recording.py", "--trace", trace_path, "--root", self.root, *extra)

    def coverage_path(self):
        return os.path.join(self.root, "packs", "mn", "coverage.json")

    def data(self):
        return load_json_file(self.coverage_path())

    def site(self, site_id="synthetic_demo"):
        data = self.data()
        for site in data["sites"] + data["fixtures"]:
            if site["id"] == site_id:
                return site
        raise AssertionError(f"{site_id} missing from the temp coverage file")

    def write_trace(self, mutate):
        trace = load_json_file(self.trace)
        mutate(trace)
        path = os.path.join(self.root, "trace.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(trace, handle)
        return path

    def test_ingest_flips_a_site_from_needs_recording_to_recorded(self):
        self.assertEqual(self.site()["status"], "needs_recording")
        before = build_coverage.render_index_rows(self.data(), include_synthetic=True)
        self.assertIn("Synthetic Demo County", before)
        self.assertIn("pill-needs", before)

        result = self.ingest(self.trace, "--allow-synthetic")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("needs_recording -> recorded", result.stdout)

        site = self.site()
        self.assertEqual(site["status"], "recorded")
        self.assertEqual(site["recording"]["trace"], "trace_synthetic_county.json")
        self.assertEqual(len(site["recording"]["sha256"]), 64)

        adapter_path = os.path.join(self.root, "packs", "mn", "rpa", "adapters",
                                    "synthetic_demo_tax.json")
        self.assertTrue(os.path.isfile(adapter_path), "ingest did not write the adapter")
        adapter = load_json_file(adapter_path)
        self.assertEqual(adapter["portal_host"], "example.gov")
        self.assertIsNone(adapter["verified_utc"], "ingest must never claim verification")
        self.assertEqual(adapter["extract"]["labels"]["parcel_id"], "Parcel ID")
        self.assertTrue(any(step["action"] == "fill" for step in adapter["steps"]))

        regenerated = run("scripts/build_coverage.py", "--root", self.root, "--include-synthetic")
        self.assertEqual(regenerated.returncode, 0, regenerated.stderr)
        page = read(os.path.join(self.root, "index.html"))
        self.assertIn("Synthetic Demo County", page)
        row = next(line for line in page.splitlines() if "Synthetic Demo County" in line)
        block = page[page.index(row): page.index(row) + 400]
        self.assertIn("pill-recorded", block, "the fixture row did not flip to Recorded")
        self.assertNotIn("Needs a recording", block)
        # A recorded site is never described as automated.
        self.assertNotIn("pill-ok", block)

    def test_ingest_registers_a_county_workflow_too(self):
        """A county site must move in the runner registry, not only in the data file."""
        def as_ramsey(trace):
            trace["portal_host"] = "beacon.schneidercorp.com"
            trace["id"] = "ramsey_tax"
            trace["pages"] = [{"url": "https://beacon.schneidercorp.com/application.aspx"}]
        path = self.write_trace(as_ramsey)
        before = load_json_file(os.path.join(self.root, "packs", "mn", "counties.json"))
        before_tier = {c["name"]: c["tier"] for c in before["counties"]}["Ramsey"]
        # Ramsey may already be automated by live verification; what this test pins
        # is that re-ingesting a trace puts the registry back to unverified.
        self.assertIn(before_tier, {"recipe_unverified", "automated"})

        # An automated county keeps its claim unless the owner forces a re-record.
        refused = self.ingest(path)
        self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
        self.assertIn("already automated", refused.stdout + refused.stderr)

        result = self.ingest(path, "--force")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("site      ramsey_tax (Ramsey)", result.stdout)
        self.assertIn("registry  Ramsey -> tier recipe_unverified", result.stdout)

        registry = load_json_file(os.path.join(self.root, "packs", "mn", "counties.json"))
        ramsey = next(c for c in registry["counties"] if c["name"] == "Ramsey")
        self.assertEqual(ramsey["tier"], "recipe_unverified")
        self.assertEqual(ramsey["adapter"], "ramsey_tax.json")
        self.assertEqual(ramsey["recorder"], "trace.json")
        self.assertEqual(registry["verification"]["recorded_sites"]["ramsey_tax"]["trace"], "trace.json")
        self.assertEqual(self.site("ramsey_tax")["status"], "recorded")

    def test_a_documents_grid_cannot_seed_a_tax_adapter(self):
        """A capture that clicked into the deed list is refused, not promoted later."""
        def as_documents(trace):
            trace["page_fields"] = [
                {"label": "Document Number", "value": "A1209269"},
                {"label": "A1209273", "value": "275500460 BLUFF VIEW GTE PLT 07/30/2025"},
            ]
        path = self.write_trace(as_documents)
        result = self.ingest(path, "--allow-synthetic")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("no parcel/tax labels", result.stdout + result.stderr)
        self.assertEqual(self.site()["status"], "needs_recording")

    def test_re_ingesting_the_same_recording_keeps_a_repaired_adapter(self):
        """The pipeline runs ingest every time; a hand-repaired recipe must survive."""
        self.assertEqual(self.ingest(self.trace, "--allow-synthetic").returncode, 0)
        adapter_path = os.path.join(self.root, "packs", "mn", "rpa", "adapters",
                                    "synthetic_demo_tax.json")
        with open(adapter_path, "r", encoding="utf-8") as handle:
            adapter = json.load(handle)
        repaired = [{"action": "navigate", "url": "https://example.gov/", "settle": 1}]
        adapter["steps"] = repaired
        with open(adapter_path, "w", encoding="utf-8") as handle:
            json.dump(adapter, handle)

        again = self.ingest(self.trace, "--allow-synthetic")
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        with open(adapter_path, "r", encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["steps"], repaired)

    def test_ingest_is_idempotent(self):
        self.assertEqual(self.ingest(self.trace, "--allow-synthetic").returncode, 0)
        first = digest(self.coverage_path())
        second = self.ingest(self.trace, "--allow-synthetic")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(digest(self.coverage_path()), first, "re-ingest changed the data file")

    def test_ingest_requires_the_synthetic_flag_for_a_fixture(self):
        result = self.ingest(self.trace)
        self.assertEqual(result.returncode, 2)
        self.assertIn("synthetic test fixture", result.stderr)
        self.assertIn("--allow-synthetic", result.stderr)
        self.assertEqual(self.site()["status"], "needs_recording")

    def assertRejected(self, result, *needles):
        self.assertEqual(result.returncode, 2, result.stdout)
        for needle in needles:
            self.assertIn(needle, result.stderr)
        self.assertEqual(self.site()["status"], "needs_recording", "a rejected trace changed the data")

    def test_rejects_an_unknown_portal(self):
        path = self.write_trace(lambda t: t.update(portal_host="not-a-county.example"))
        self.assertRejected(self.ingest(path, "--allow-synthetic"),
                            "no coverage entry has the host", "add it to packs/mn/coverage.json")

    def test_rejects_a_trace_with_no_results_page(self):
        path = self.write_trace(lambda t: t.update(page_fields=[]))
        self.assertRejected(self.ingest(path, "--allow-synthetic"),
                            "no 'page_fields'", "results* page")

    def test_rejects_a_trace_with_no_steps(self):
        path = self.write_trace(lambda t: t.update(steps=[]))
        self.assertRejected(self.ingest(path, "--allow-synthetic"),
                            "no 'steps'", "Start recording")

    def test_rejects_a_trace_without_a_fill(self):
        def only_clicks(trace):
            trace["steps"] = [step for step in trace["steps"] if step["action"] != "fill"]
        path = self.write_trace(only_clicks)
        self.assertRejected(self.ingest(path, "--allow-synthetic"),
                            "no 'fill' step", "type the landmark")

    def test_rejects_an_action_the_runner_cannot_replay(self):
        def weird(trace):
            trace["steps"].append({"action": "hover", "selector": "#menu"})
        path = self.write_trace(weird)
        self.assertRejected(self.ingest(path, "--allow-synthetic"),
                            "cannot replay", "hover")

    def test_rejects_client_identifiers(self):
        def leak(trace):
            trace["page_fields"].append({"label": "Notes", "value": "SSN 123-45-6789"})
        path = self.write_trace(leak)
        self.assertRejected(self.ingest(path, "--allow-synthetic"),
                            "Social Security number", "never record a client file")

    def test_rejects_a_label_that_should_have_been_redacted(self):
        def leak(trace):
            trace["page_fields"].append({"label": "SSN", "value": "000000000"})
        path = self.write_trace(leak)
        self.assertRejected(self.ingest(path, "--allow-synthetic"),
                            "labelled", "redacts")

    def test_rejects_a_trace_from_another_portal(self):
        def unknown(trace):
            trace["portal_host"] = "synthetic_demo.example.org"
        path = self.write_trace(unknown)
        self.assertRejected(self.ingest(path, "--allow-synthetic"),
                            "no coverage entry has the host")

    def test_rejects_unparseable_json(self):
        path = os.path.join(self.root, "broken.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"schema_version": 1, "steps": [')
        self.assertRejected(self.ingest(path, "--allow-synthetic"),
                            "not valid JSON", "Download the .json again")

    def test_rejects_a_newer_schema(self):
        path = self.write_trace(lambda t: t.update(schema_version=99))
        self.assertRejected(self.ingest(path, "--allow-synthetic"),
                            "schema_version 99", "newer than this kit")


if __name__ == "__main__":
    unittest.main()
