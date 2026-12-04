"""The portal-issue relay (worker/) as the kit actually ships it.

The worker's behaviour is tested in JavaScript, in the same file that is deployed
(`worker/issue-worker.test.mjs`), because re-implementing it in Python would test a
copy. What this file adds is the part Python owns: the worker must not drift from
the local scrubber's contract, and CI (which runs the Python suite) must fail when
the JS contract breaks.
"""

import json
import os
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKER = os.path.join(ROOT, "worker")
sys_path = os.path.join(ROOT, "scripts")
import sys  # noqa: E402

sys.path.insert(0, sys_path)
import scrub_and_report  # noqa: E402

NODE = shutil.which("node")


def read(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


class WorkerContractTests(unittest.TestCase):
    def setUp(self):
        self.source = read(os.path.join(WORKER, "issue-worker.js"))

    def test_the_worker_whitelists_exactly_what_the_scrubber_sends(self):
        for field in scrub_and_report.ALLOWED_FIELDS:
            self.assertIn(f'"{field}"', self.source,
                          f"{field} is in scrub_and_report.ALLOWED_FIELDS but not the worker")
        # And nothing beyond it: the worker's list is the documented set.
        self.assertIn("export const ALLOWED_FIELDS", self.source)
        self.assertEqual(self.source.count('"proposed_selector_fix"'), 1)

    def test_the_worker_carries_its_own_pii_second_pass(self):
        self.assertIn("export function scrub", self.source)
        self.assertIn("export function residue", self.source)
        self.assertIn("residual PII after scrubbing", self.source)
        # The shapes that matter for portal reports must all be present.
        for shape in ("ssn", "email", "phone", "account", "address", "parcel_id"):
            self.assertIn(shape, self.source, f"no {shape} redaction")

    def test_no_github_token_is_committed(self):
        for path in ("issue-worker.js", "wrangler.toml", "README.md", "package.json"):
            text = read(os.path.join(WORKER, path))
            for prefix in ("ghp_", "github_pat_", "gho_", "ghs_"):
                self.assertNotIn(prefix, text, f"{path} looks like it embeds a token")

    def test_the_worker_ships_with_deploy_instructions_and_no_live_url(self):
        readme = read(os.path.join(WORKER, "README.md"))
        self.assertIn("npx wrangler secret put GITHUB_TOKEN", readme)
        self.assertIn("diagnostics.issue_worker_url", readme)
        self.assertNotIn("workers.dev/", readme.replace("*.workers.dev", ""),
                         "the README must not claim a deployed URL")

    def test_the_cap_matches_the_scrubber(self):
        self.assertIn(f"MAX_BYTES = {scrub_and_report.MAX_PAYLOAD_BYTES}", self.source)


@unittest.skipUnless(NODE, "node is not installed; CI installs Node 20")
class WorkerRuntimeTests(unittest.TestCase):
    """Run the deployed module's own tests. Skips only when Node is absent."""

    def test_worker_contract_tests_pass(self):
        completed = subprocess.run(
            [NODE, "--test", "issue-worker.test.mjs"],
            cwd=WORKER, capture_output=True, text=True, timeout=120,
        )
        output = completed.stdout + completed.stderr
        self.assertEqual(completed.returncode, 0, output[-4000:])
        self.assertIn("# fail 0", output)

    def test_the_worker_parses_as_an_es_module(self):
        completed = subprocess.run(
            [NODE, "--check", "issue-worker.js"],
            cwd=WORKER, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_allowed_fields_match_the_python_scrubber_at_runtime(self):
        script = (
            "import('./issue-worker.js').then(m => "
            "console.log(JSON.stringify(m.ALLOWED_FIELDS))).catch(e => {"
            "console.error(e); process.exit(1);});"
        )
        completed = subprocess.run(
            [NODE, "-e", script],
            cwd=WORKER, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout.strip().splitlines()[-1]),
                         list(scrub_and_report.ALLOWED_FIELDS))


if __name__ == "__main__":
    unittest.main()
