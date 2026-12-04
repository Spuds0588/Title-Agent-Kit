#!/usr/bin/env python3
"""`automated` is granted by evidence, and revoked by the same tooling.

Promotion reads a real live-verifier report, requires a passing run from the site's
own host with every adapter label present and a fresh timestamp, writes the baseline
into `packs/mn/rpa/live_checks.json`, and only then flips `recorded -> automated`.
These tests drive the real CLIs against a temporary copy of the kit, including a
synthetic site that walks `needs_recording -> recorded -> automated` and back.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import validate as validate_module  # noqa: E402

SYNTHETIC_ADAPTER = "synthetic_demo_tax"
SYNTHETIC_FIELDS = {
    "parcel_id": "000-000-000",
    "owner_name": "SYNTHETIC OWNER (fixture)",
    "total_tax": "$1,234.56",
    "land_system": "Abstract",
}


def read(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def load(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write(path, data):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")


def run(*args, cwd=ROOT):
    return subprocess.run([sys.executable, *args], cwd=cwd, capture_output=True, text=True)


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class PromotionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        shutil.copytree(os.path.join(ROOT, "packs"), os.path.join(self.root, "packs"))
        shutil.copy(os.path.join(ROOT, "index.html"), self.root)
        # The committed data carries no synthetic site; the temp copy gets one so the
        # whole loop can be walked without touching real coverage.
        self.install_fixture()
        # The fixture needs a baseline check of its own; inject it into the temp
        # live_checks.json so the committed file stays free of anything synthetic.
        self.checks_path = os.path.join(self.root, "packs", "mn", "rpa", "live_checks.json")
        checks = load(self.checks_path)
        checks["checks"].append({
            "id": SYNTHETIC_ADAPTER,
            "adapter": SYNTHETIC_ADAPTER,
            "county": None,
            "args": ["--parcel", "000-000-000"],
            "landmark": "1 Test Fixture Way (invented)",
            "expect": [{"field": "parcel_id", "match": "digits", "value": "000000000",
                        "required": True}],
        })
        write(self.checks_path, checks)

    def tearDown(self):
        self.tmp.cleanup()

    # -- helpers ---------------------------------------------------------------

    def install_fixture(self):
        path = self.path("packs", "mn", "coverage.json")
        data = load(path)
        fixture = load(os.path.join(ROOT, "tests", "fixtures", "coverage_synthetic.json"))
        data.setdefault("fixtures", [])
        data["fixtures"] = [site for site in data["fixtures"] if site.get("id") != fixture["id"]]
        data["fixtures"].append(fixture)
        write(path, data)

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def coverage(self):
        return load(self.path("packs", "mn", "coverage.json"))

    def site(self, site_id="synthetic_demo"):
        data = self.coverage()
        for site in data["sites"] + data["fixtures"]:
            if site["id"] == site_id:
                return site
        raise AssertionError(f"{site_id} missing")

    def report(self, **overrides) -> str:
        result = {
            "id": SYNTHETIC_ADAPTER,
            "adapter": SYNTHETIC_ADAPTER,
            "landmark": "1 Test Fixture Way (invented)",
            "status": "pass",
            "url": "https://example.gov/synthetic?search=1",
            "started_utc": now_iso(),
            "finished_utc": now_iso(),
            "fields": dict(SYNTHETIC_FIELDS),
            "missing_fields": [],
            "comparisons": [],
        }
        result.update(overrides)
        path = self.path("report.json")
        write(path, {"checked_utc": now_iso(), "results": [result]})
        return path

    def promote(self, report_path, *extra):
        return run("scripts/promote_coverage.py", "--report", report_path,
                   "--root", self.root, "--allow-synthetic", *extra)

    def ingest(self):
        result = run("scripts/ingest_recording.py", "--trace",
                     os.path.join(ROOT, "tests", "fixtures", "trace_synthetic_county.json"),
                     "--root", self.root, "--allow-synthetic")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def baseline(self, site_id="synthetic_demo"):
        return (load(self.checks_path).get("verification") or {}).get(site_id)

    def problems(self):
        found = validate_module.Problems()
        validate_module.check_verification_baselines(self.root, found)
        return found.items

    # -- accept ----------------------------------------------------------------

    def test_full_loop_needs_recording_to_recorded_to_automated(self):
        self.assertEqual(self.site()["status"], "needs_recording")

        # Promotion alone cannot skip the recording step.
        blocked = self.promote(self.report())
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("Ingest a recording first", blocked.stderr)

        self.ingest()
        self.assertEqual(self.site()["status"], "recorded")

        promoted = self.promote(self.report())
        self.assertEqual(promoted.returncode, 0, promoted.stdout + promoted.stderr)
        self.assertIn("recorded -> automated", promoted.stdout)

        site = self.site()
        self.assertEqual(site["status"], "automated")
        entry = self.baseline()
        self.assertEqual(entry["result"], "pass")
        self.assertEqual(entry["verified_utc"], site["verified_utc"])
        self.assertEqual(entry["checked_host"], "example.gov")
        self.assertEqual(entry["adapters"][SYNTHETIC_ADAPTER]["result"], "pass")
        self.assertIn("parcel_id", entry["labels"])
        self.assertEqual(len(entry["report_sha256"]), 64)

        page = read(self.path("index.html"))
        row = next(line for line in page.splitlines() if "Synthetic Demo County" in line)
        block = page[page.index(row): page.index(row) + 400]
        self.assertIn("pill-ok", block, "promoted fixture should render as Automated")

        self.assertEqual(self.problems(), [])
        self.assertEqual(run("scripts/build_coverage.py", "--check", "--root", self.root,
                         "--include-synthetic").returncode, 0)

    def test_repromotion_refreshes_and_stays_stable(self):
        self.ingest()
        self.assertEqual(self.promote(self.report()).returncode, 0)
        first = read(self.path("index.html"))

        # A later passing run refreshes the timestamp without changing the page.
        later = (datetime.now(timezone.utc) + timedelta(minutes=5)).replace(microsecond=0) \
            .isoformat().replace("+00:00", "Z")
        refreshed = self.promote(self.report(finished_utc=later))
        self.assertEqual(refreshed.returncode, 0, refreshed.stderr)
        self.assertIn("refreshed", refreshed.stdout)
        self.assertEqual(read(self.path("index.html")), first)
        self.assertEqual(self.site()["verified_utc"], later)
        self.assertEqual(run("scripts/build_coverage.py", "--check", "--root", self.root,
                         "--include-synthetic").returncode, 0)

    # -- reject ----------------------------------------------------------------

    def assertRefused(self, result, *needles):
        self.assertEqual(result.returncode, 2, result.stdout)
        for needle in needles:
            self.assertIn(needle, result.stderr)

    def assertUntouched(self, before):
        self.assertEqual(load(self.path("packs", "mn", "coverage.json")), before["coverage"])
        self.assertEqual(load(self.checks_path), before["checks"])
        self.assertEqual(read(self.path("index.html")), before["page"])

    def snapshot(self):
        return {"coverage": self.coverage(), "checks": load(self.checks_path),
                "page": read(self.path("index.html"))}

    def test_rejects_a_site_with_no_baseline_check(self):
        self.ingest()
        checks = load(self.checks_path)
        checks["checks"] = [check for check in checks["checks"]
                            if check["id"] != SYNTHETIC_ADAPTER]
        write(self.checks_path, checks)
        before = self.snapshot()
        refused = self.promote(self.report())
        self.assertRefused(refused, "no check for adapter", "no baseline to promote against")
        self.assertUntouched(before)

    def test_rejects_a_failing_run(self):
        self.ingest()
        before = self.snapshot()
        refused = self.promote(self.report(status="mismatch",
                                           reason="parcel_id: '999' != '000'"))
        self.assertRefused(refused, "did not pass", "mismatch", "cannot promote")
        self.assertUntouched(before)

    def test_rejects_a_stale_run(self):
        self.ingest()
        old = (datetime.now(timezone.utc) - timedelta(days=90)) \
            .replace(microsecond=0).isoformat().replace("+00:00", "Z")
        before = self.snapshot()
        refused = self.promote(self.report(finished_utc=old), "--max-age-days", "30")
        self.assertRefused(refused, "stale baseline", "older than --max-age-days 30")
        self.assertUntouched(before)

    def test_rejects_a_run_from_another_host(self):
        self.ingest()
        before = self.snapshot()
        refused = self.promote(self.report(url="https://other-county.example/synthetic"))
        self.assertRefused(refused, "read 'other-county.example'", "not evidence for this site")
        self.assertUntouched(before)

    def test_a_declared_record_host_is_the_same_portals_evidence(self):
        """Scott searches on one county host and prints the record on another."""
        self.ingest()
        path = self.path("packs", "mn", "coverage.json")
        data = load(path)
        for site in data["fixtures"]:
            if site["id"] == "synthetic_demo":
                site["evidence_hosts"] = ["records.example.gov"]
        write(path, data)
        promoted = self.promote(self.report(url="https://records.example.gov/synthetic?pin=1"))
        self.assertEqual(promoted.returncode, 0, promoted.stdout + promoted.stderr)
        entry = self.baseline()
        self.assertEqual(entry["checked_host"], "records.example.gov")
        self.assertEqual(entry["entry_url"], self.site()["recorder_entry"])
        # The declaration is narrow: a run on another host revokes the claim again.
        revoked = self.promote(self.report(url="https://elsewhere.example/x"))
        self.assertIn("demoted", revoked.stdout)
        self.assertEqual(self.site()["status"], "recorded")

    def test_rejects_a_run_missing_an_adapter_label(self):
        self.ingest()
        fields = dict(SYNTHETIC_FIELDS)
        del fields["land_system"]
        before = self.snapshot()
        refused = self.promote(self.report(fields=fields))
        self.assertRefused(refused, "land_system", "did not come back from the live page")
        self.assertUntouched(before)

    def test_rejects_a_run_that_read_nothing(self):
        self.ingest()
        before = self.snapshot()
        refused = self.promote(self.report(fields={}))
        self.assertRefused(refused, "extracted no fields", "not a pass")
        self.assertUntouched(before)

    # -- demotion --------------------------------------------------------------

    def test_a_failing_run_revokes_an_automated_claim(self):
        self.ingest()
        self.assertEqual(self.promote(self.report()).returncode, 0)
        self.assertEqual(self.site()["status"], "automated")

        revoked = self.promote(self.report(status="stuck", reason="portal refused the connection"))
        self.assertEqual(revoked.returncode, 0, revoked.stderr)
        self.assertIn("demoted", revoked.stdout)
        self.assertIn("synthetic_demo", revoked.stdout)
        site = self.site()
        self.assertEqual(site["status"], "recorded")
        self.assertIsNone(site["verified_utc"])
        self.assertEqual(self.baseline()["result"], "fail")

        page = read(self.path("index.html"))
        row = next(line for line in page.splitlines() if "Synthetic Demo County" in line)
        block = page[page.index(row): page.index(row) + 400]
        self.assertIn("pill-recorded", block, "a revoked claim must render as Recorded")
        self.assertNotIn("pill-ok", block)
        self.assertEqual(self.problems(), [])

    # -- validate --------------------------------------------------------------

    def test_validate_fails_on_an_automated_site_without_a_baseline(self):
        self.ingest()
        self.assertEqual(self.promote(self.report()).returncode, 0)
        self.assertEqual(self.problems(), [])

        # Hand-edit the temp data to claim automation with no evidence.
        data = self.coverage()
        for site in data["fixtures"]:
            if site["id"] == "synthetic_demo":
                site["verified_utc"] = now_iso()
        write(self.path("packs", "mn", "coverage.json"), data)
        checks = load(self.checks_path)
        del checks["verification"]["synthetic_demo"]
        write(self.checks_path, checks)

        problems = self.problems()
        self.assertTrue(problems)
        joined = " | ".join(problems)
        self.assertIn("synthetic_demo", joined)
        self.assertIn("no 'verification.synthetic_demo' baseline", joined)

    def test_validate_rejects_a_mismatched_baseline_timestamp(self):
        self.ingest()
        self.assertEqual(self.promote(self.report()).returncode, 0)
        checks = load(self.checks_path)
        checks["verification"]["synthetic_demo"]["verified_utc"] = "2020-01-01T00:00:00Z"
        write(self.checks_path, checks)
        joined = " | ".join(self.problems())
        self.assertIn("does not match baseline verified_utc", joined)


class CommittedEvidenceTest(unittest.TestCase):
    """The shipped data must already satisfy the rule, with no synthetic anything."""

    @classmethod
    def setUpClass(cls):
        cls.coverage = load(os.path.join(ROOT, "packs", "mn", "coverage.json"))
        cls.checks = load(os.path.join(ROOT, "packs", "mn", "rpa", "live_checks.json"))

    def test_every_automated_site_is_backed_by_its_baseline(self):
        baseline = self.checks.get("verification") or {}
        automated = [site for site in self.coverage["sites"] if site["status"] == "automated"]
        self.assertTrue(automated, "the committed data should still claim some automation")
        for site in automated:
            entry = baseline.get(site["id"])
            self.assertIsNotNone(entry, f"{site['id']} is automated with no baseline")
            self.assertEqual(entry["result"], "pass")
            self.assertEqual(entry["verified_utc"], site["verified_utc"])
            self.assertTrue(entry["checked_host"])
            self.assertTrue(entry["landmark_present"])
            self.assertEqual(len(entry["report_sha256"]), 64)
            for name in site["adapters"]:
                adapter_id = name[:-5] if name.endswith(".json") else name
                self.assertEqual(entry["adapters"][adapter_id]["result"], "pass")

    def test_no_automated_site_is_a_recipe_unverified_county(self):
        registry = {county["name"]: county
                    for county in load(os.path.join(ROOT, "packs", "mn", "counties.json"))["counties"]}
        for site in self.coverage["sites"]:
            if site["status"] == "automated" and site.get("county"):
                self.assertEqual(registry[site["county"]]["tier"], "automated", site["id"])

    def test_the_published_county_row_agrees_with_its_site(self):
        """`index.html` and COVERAGE.md render the county row, not the site."""
        by_site = {county.get("site_id"): county for county in self.coverage["counties"]}
        for site in self.coverage["sites"]:
            row = by_site.get(site["id"])
            if row is None:
                continue
            self.assertEqual(row["status"], site["status"],
                             f"{site['id']} is {site['status']} but its county row says "
                             f"{row['status']}")

    def test_ramsey_is_automated_with_a_proven_live_baseline(self):
        entry = (self.checks.get("verification") or {}).get("ramsey_tax")
        self.assertIsNotNone(entry, "ramsey_tax has no live_checks baseline")
        self.assertEqual(entry["result"], "pass")
        self.assertEqual(entry["checked_host"], "beacon.schneidercorp.com")
        self.assertEqual(entry["adapters"]["ramsey_tax"]["result"], "pass")
        self.assertIn("total_tax", entry["labels"])
        self.assertIn("owner_name", entry["labels"])

    def test_shipped_outputs_and_data_have_no_synthetic_site(self):
        for relative in ("packs/mn/coverage.json", "index.html", "packs/mn/COVERAGE.md",
                         "extension/RECORDING_GUIDE.md"):
            text = read(os.path.join(ROOT, relative))
            self.assertNotIn("Synthetic Demo County", text, relative)
            self.assertNotIn("example.gov", text, relative)

    def test_shipped_validate_passes(self):
        problems = validate_module.validate(ROOT)
        self.assertEqual(problems.items, [])


if __name__ == "__main__":
    unittest.main()
