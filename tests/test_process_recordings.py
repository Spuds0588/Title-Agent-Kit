"""The one-command post-recording chain: ingest -> baseline -> verify -> promote.

These tests pin the pieces that decide whether a trace is waiting, what arguments
the live read needs, and what a generated baseline is allowed to claim. The live
reads themselves are stubbed; the real chain is exercised by running the script.
"""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import process_recordings as pipeline  # noqa: E402

ANOKA_TRACE = {
    "site_id": "anoka_tax",
    "portal_host": "prtpublicweb.co.anoka.mn.us",
    "finished_utc": "2026-12-04T18:33:48Z",
    "steps": [
        {"action": "click", "selector": "#btAgree", "note": "Agree"},
        {"action": "fill", "selector": "#inpNumber", "note": "field: OR  Address No.", "value": "2100"},
        {"action": "fill", "selector": "#inpStreet", "note": "field: Street", "value": "3RD"},
        {"action": "click", "selector": "#btSearch", "note": "Search"},
    ],
    "page_fields": [{"label": "Parcel ID", "value": "10-30-24-41-0001"},
                    {"label": "Owner", "value": "ANOKA COUNTY OF"}],
}

SITE = {
    "id": "anoka_tax",
    "label": "Anoka County (GCS Public Access)",
    "county": "Anoka",
    "kind": "county_tax",
    "status": "recorded",
    "adapters": ["anoka_tax.json"],
    "recorder_entry": "https://prtpublicweb.co.anoka.mn.us/search/commonsearch.aspx?mode=combined",
    "landmark": "2100 3rd Ave, Anoka (county government center)",
    "verified_utc": None,
}

ADAPTER = {
    "id": "anoka_tax",
    "steps": [
        {"action": "fill", "selector": "#inpNumber", "value": "{{house_number}}"},
        {"action": "fill", "selector": "#inpStreet", "value": "{{street}}"},
        {"action": "click", "selector": "#btSearch"},
    ],
    "extract": {"strategy": "labeled_lines",
                "labels": {"parcel_id": "Parcel ID", "owner_name": "Owner",
                           "tax_year": "Tax Year", "total_tax": "Total Tax"}},
}


SCOTT_TRACE = {
    "site_id": "scott_tax",
    "portal_host": "www2.co.scott.mn.us",
    "finished_utc": "2026-12-04T20:25:31Z",
    "steps": [
        {"action": "fill", "selector": "#piHouseNo", "value": "2071"},
        {"action": "fill", "selector": "#piStreet", "value": "kestrel"},
        {"action": "click", "selector": "#searchPropInfo", "note": "Search"},
        {"action": "fill", "selector": "#Menu275500460",
         "value": "https://publicaccess.scottcountymn.gov/Datalets/Datalet.aspx"
                  "?UseSearch=no&pin=275500460"},
    ],
    "page_fields": [{"label": "PARID: 275500460", "value": "ROLL: REAL PROPERTY"},
                    {"label": "Property Address", "value": "2071 KESTREL DR"}],
}

SCOTT_ADAPTER = {
    "id": "scott_tax",
    "steps": [
        {"action": "navigate", "url": "https://publicaccess.scottcountymn.gov/Datalets/"
                                      "Datalet.aspx?pin={{parcel_id_stripped}}"},
        {"action": "fill", "selector": "#piHouseNo", "value": "{{house_number}}"},
        {"action": "fill", "selector": "#piStreet", "value": "{{street}}"},
    ],
}


def make_root(tmp: str, recordings: dict, sites: list[dict], checks: dict | None = None) -> str:
    os.makedirs(os.path.join(tmp, "recordings"), exist_ok=True)
    os.makedirs(os.path.join(tmp, "packs", "mn", "rpa"), exist_ok=True)
    for name, payload in recordings.items():
        with open(os.path.join(tmp, "recordings", name), "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
    with open(os.path.join(tmp, "packs", "mn", "coverage.json"), "w", encoding="utf-8") as handle:
        json.dump({"sites": sites, "counties": []}, handle)
    with open(os.path.join(tmp, "packs", "mn", "rpa", "live_checks.json"), "w",
              encoding="utf-8") as handle:
        json.dump(checks or {"purpose": "test", "checks": [], "verification": {}}, handle)
    return tmp


class TraceTests(unittest.TestCase):
    def test_a_search_page_trace_is_not_usable(self):
        trace = dict(ANOKA_TRACE, page_fields=[])
        self.assertFalse(pipeline.usable(trace))
        self.assertTrue(pipeline.usable(ANOKA_TRACE))

    def test_the_address_is_rebuilt_from_the_two_address_fills(self):
        self.assertEqual(pipeline.address_from_trace(ANOKA_TRACE), "2100 3RD")

    def test_runner_args_follow_the_placeholders_the_adapter_uses(self):
        self.assertEqual(pipeline.adapter_args(ADAPTER, ANOKA_TRACE), ["--address", "2100 3RD"])
        parcel_adapter = {"steps": [{"action": "fill", "value": "{{parcel_id}}"}]}
        self.assertEqual(pipeline.adapter_args(parcel_adapter, ANOKA_TRACE),
                         ["--parcel", "10-30-24-41-0001"])


class PlanTests(unittest.TestCase):
    def test_the_newest_usable_trace_wins_and_automated_sites_are_skipped(self):
        older = dict(ANOKA_TRACE, finished_utc="2026-12-04T18:33:42Z")
        ramsey = dict(ANOKA_TRACE, site_id="ramsey_tax", portal_host="beacon.schneidercorp.com")
        sites = [SITE, dict(SITE, id="ramsey_tax", county="Ramsey", status="automated",
                            adapters=["ramsey_tax.json"],
                            recorder_entry="https://beacon.schneidercorp.com/x")]
        with tempfile.TemporaryDirectory() as tmp:
            make_root(tmp, {"anoka_tax-old.json": older, "anoka_tax-new.json": ANOKA_TRACE,
                            "ramsey_tax.json": ramsey}, sites)
            doc = pipeline.plan(tmp)
        self.assertEqual([job["site_id"] for job in doc["jobs"]], ["anoka_tax"])
        self.assertEqual(doc["jobs"][0]["entry"]["file"], "anoka_tax-new.json")
        reasons = {entry["file"]: entry["why"] for entry in doc["skipped"]}
        self.assertIn("superseded", reasons["anoka_tax-old.json"])
        self.assertIn("already automated", reasons["ramsey_tax.json"])

    def test_a_trace_from_another_host_is_refused(self):
        trace = dict(ANOKA_TRACE, portal_host="example.gov")
        with tempfile.TemporaryDirectory() as tmp:
            make_root(tmp, {"anoka_tax.json": trace}, [SITE])
            doc = pipeline.plan(tmp)
        self.assertEqual(doc["jobs"], [])
        self.assertIn("!= portal", doc["skipped"][0]["why"])


class LandingPageTests(unittest.TestCase):
    def test_a_deed_grid_is_not_a_tax_landing_page(self):
        trace = dict(ANOKA_TRACE, page_fields=[
            {"label": "Document Number", "value": "A1209269"},
            {"label": "A1209273", "value": "275500460 BLUFF VIEW GTE PLT"}])
        self.assertIn("no parcel/tax labels", pipeline.landing_page_problem(trace, SITE))
        self.assertEqual(pipeline.landing_page_problem(ANOKA_TRACE, SITE), "")

    def test_the_rule_only_applies_to_tax_sites(self):
        trace = dict(ANOKA_TRACE, page_fields=[{"label": "Case Number", "value": "27-CV"}])
        self.assertEqual(pipeline.landing_page_problem(trace, dict(SITE, kind="entity")), "")


class BaselineTests(unittest.TestCase):
    def fields(self):
        return {"parcel_id": "10-30-24-41-0001", "owner_name": "ANOKA COUNTY OF",
                "tax_year": "2026", "total_tax": "$1,234.56"}

    def test_parcel_ids_are_compared_as_digits_and_key_labels_are_required(self):
        entry = pipeline.baseline_from_fields(ADAPTER, self.fields(), SITE,
                                              ["--address", "2100 3RD"], "anoka.json")
        by_field = {item["field"]: item for item in entry["expect"]}
        self.assertEqual(by_field["parcel_id"]["match"], "digits")
        self.assertEqual(by_field["parcel_id"]["value"], "103024410001")
        self.assertTrue(by_field["owner_name"]["required"])
        self.assertFalse(by_field["total_tax"]["required"])
        self.assertEqual(entry["args"], ["--address", "2100 3RD"])
        self.assertEqual(entry["id"], "anoka_tax")

    def test_labels_the_live_read_did_not_return_are_not_invented(self):
        fields = {"parcel_id": "10-30-24-41-0001"}
        entry = pipeline.baseline_from_fields(ADAPTER, fields, SITE, ["--address", "x"], "a.json")
        self.assertEqual([item["field"] for item in entry["expect"]], ["parcel_id"])

    def test_a_read_with_no_declared_labels_creates_no_baseline(self):
        self.assertIsNone(pipeline.baseline_from_fields(ADAPTER, {}, SITE, [], "a.json"))


class ChainTests(unittest.TestCase):
    def stubs(self, verify_status="pass"):
        calls = []

        def ingest(path, dry_run, force=False):
            calls.append(("ingest", os.path.basename(path)))
            return 0, {"previous_status": "needs_recording", "status": "recorded",
                       "adapter": "anoka_tax.json"}

        def read(adapter_path, args, headless, timeout):
            calls.append(("read", tuple(args)))
            return {"status": "pass", "fields": {"parcel_id": "10-30-24-41-0001",
                                                 "owner_name": "ANOKA COUNTY OF"},
                    "url": "https://prtpublicweb.co.anoka.mn.us/parcel"}

        def verify(adapter_id, report, headless, timeout):
            calls.append(("verify", adapter_id))
            return 0, {"results": [{"id": adapter_id, "adapter": adapter_id,
                                    "status": verify_status,
                                    "reason": "" if verify_status == "pass" else "no result panel"}]}

        def promote(report):
            calls.append(("promote", os.path.basename(report)))
            return 0, {"promoted": ["anoka_tax"], "refreshed": [], "demoted": []}

        def rebuild():
            calls.append(("rebuild", ""))
            return 0, "wrote: index.html"

        return {"ingest": ingest, "read": read, "verify": verify, "promote": promote,
                "rebuild": rebuild}, calls

    def prepare(self, tmp):
        make_root(tmp, {"anoka_tax.json": ANOKA_TRACE}, [SITE])
        os.makedirs(os.path.join(tmp, "packs", "mn", "rpa", "adapters"), exist_ok=True)
        with open(os.path.join(tmp, "packs", "mn", "rpa", "adapters", "anoka_tax.json"),
                  "w", encoding="utf-8") as handle:
            json.dump(ADAPTER, handle)
        return pipeline.plan(tmp)["jobs"][0]

    def test_a_passing_chain_writes_the_baseline_and_promotes(self):
        deps, calls = self.stubs()
        with tempfile.TemporaryDirectory() as tmp:
            job = self.prepare(tmp)
            result = pipeline.process_job(job, tmp, deps=deps)
            checks = pipeline.load(os.path.join(tmp, pipeline.CHECKS))
        self.assertEqual(result["status"], "automated")
        self.assertTrue(result["promoted"])
        self.assertEqual([name for name, _ in calls],
                         ["ingest", "read", "verify", "promote", "rebuild"])
        self.assertEqual(len(checks["checks"]), 1)
        self.assertEqual(checks["checks"][0]["args"], ["--address", "2100 3RD"])

    def test_a_failing_verify_stops_before_promotion_and_drops_the_baseline(self):
        deps, calls = self.stubs(verify_status="stuck")
        with tempfile.TemporaryDirectory() as tmp:
            job = self.prepare(tmp)
            result = pipeline.process_job(job, tmp, deps=deps)
            checks = pipeline.load(os.path.join(tmp, pipeline.CHECKS))
        self.assertEqual(result["status"], "stuck")
        self.assertFalse(result["promoted"])
        self.assertNotIn("promote", [name for name, _ in calls])
        # A baseline that the adapter could not pass is not evidence of anything.
        self.assertEqual(checks["checks"], [])

    def test_refreshing_replaces_the_snapshot_without_reingesting(self):
        deps, calls = self.stubs()
        with tempfile.TemporaryDirectory() as tmp:
            job = self.prepare(tmp)
            job["refresh_baseline"] = True
            job["skip_ingest"] = True
            stale = {"checks": [{"id": "anoka_tax", "adapter": "anoka_tax",
                                  "expect": [{"field": "parcel_id", "match": "digits",
                                              "value": "999999999999", "required": True}]}],
                     "verification": {}}
            pipeline.save(os.path.join(tmp, pipeline.CHECKS), stale)
            pipeline.process_job(job, tmp, deps=deps)
            checks = pipeline.load(os.path.join(tmp, pipeline.CHECKS))
        self.assertNotIn("ingest", [name for name, _ in calls])
        self.assertIn("read", [name for name, _ in calls])
        self.assertEqual(len(checks["checks"]), 1)
        values = [item["value"] for item in checks["checks"][0]["expect"]]
        self.assertIn("103024410001", values)

    def test_refresh_baseline_picks_up_an_automated_site_to_reverify(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_root(tmp, {"anoka_tax.json": ANOKA_TRACE}, [dict(SITE, status="automated")])
            self.assertEqual(pipeline.plan(tmp)["jobs"], [])
            jobs = pipeline.plan(tmp, refresh_baseline=True)["jobs"]
        self.assertEqual(len(jobs), 1)
        self.assertTrue(jobs[0]["skip_ingest"], "a re-verify must not rewrite the adapter")

    def test_an_existing_baseline_is_reused_not_rewritten(self):
        deps, calls = self.stubs()
        with tempfile.TemporaryDirectory() as tmp:
            job = self.prepare(tmp)
            existing = {"checks": [{"id": "anoka_tax", "adapter": "anoka_tax",
                                    "expect": [{"field": "parcel_id", "match": "digits",
                                                "value": "103024410001", "required": True}]}],
                        "verification": {}}
            pipeline.save(os.path.join(tmp, pipeline.CHECKS), existing)
            pipeline.process_job(job, tmp, deps=deps)
            checks = pipeline.load(os.path.join(tmp, pipeline.CHECKS))
        self.assertEqual(len(checks["checks"]), 1)
        self.assertNotIn("read", [name for name, _ in calls])


class TraceInferenceTests(unittest.TestCase):
    """What the pipeline reads out of a trace before it opens the portal."""

    def test_the_parcel_id_is_read_from_an_inline_parid_label(self):
        self.assertEqual(pipeline.parcel_from_trace(SCOTT_TRACE), "275500460")

    def test_the_parcel_id_falls_back_to_the_record_urls_pin(self):
        trace = {**SCOTT_TRACE, "page_fields": []}
        self.assertEqual(pipeline.parcel_from_trace(trace), "275500460")

    def test_the_street_is_kept_when_the_field_is_pi_street(self):
        self.assertEqual(pipeline.address_from_trace(SCOTT_TRACE), "2071 kestrel")

    def test_a_single_search_box_falls_back_to_the_result_pages_address(self):
        """Dakota and Carver are Esri widgets: one box, no address-labelled field."""
        trace = {
            "steps": [{"action": "fill", "selector": "div#app input",
                       "value": "12805 Morgan Ave S"},
                      {"action": "click", "selector": "div[role='listbox'] div"}],
            "page_fields": [{"label": "Owner", "value": "PLACE TOWNHOME OWNERS"},
                            {"label": "Property Address", "value": "12805 MORGAN AVE S"}],
        }
        self.assertEqual(pipeline.address_from_trace(trace), "12805 MORGAN AVE S")

    def test_a_recipe_can_need_the_parcel_and_the_address(self):
        self.assertEqual(pipeline.adapter_args(SCOTT_ADAPTER, SCOTT_TRACE),
                         ["--parcel", "275500460", "--address", "2071 kestrel"])

    def test_a_placeholder_inside_a_navigate_url_counts(self):
        adapter = {"steps": [{"action": "navigate",
                              "url": "https://example.gov/datalet?pin={{parcel_id_stripped}}"}]}
        self.assertEqual(pipeline.adapter_args(adapter, SCOTT_TRACE), ["--parcel", "275500460"])


if __name__ == "__main__":
    unittest.main()
