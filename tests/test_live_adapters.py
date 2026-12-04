"""Opt-in live verification of shipped adapters.

The default suite never touches a government portal. This test runs the real
runner against the live portals only when explicitly asked:

    TAK_LIVE=1 python3 -m unittest tests.test_live_adapters -v

Without the env var it skips, so `python3 -m unittest discover -s tests` stays
fast, offline and deterministic in CI.
"""

import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "verify_live_adapters.py")


def _enabled() -> bool:
    return os.environ.get("TAK_LIVE") == "1"


@unittest.skipUnless(_enabled(), "set TAK_LIVE=1 to verify adapters against live portals")
class LiveAdapterTests(unittest.TestCase):
    def test_shipped_adapters_match_known_good_values(self):
        env = dict(os.environ)
        env.setdefault("TAK_LIVE", "1")
        completed = subprocess.run(
            [sys.executable, SCRIPT, "--headless", "--json"],
            capture_output=True, text=True, timeout=600, check=False, cwd=ROOT, env=env,
        )
        # 0 = all passed. 4 = Stuck (portal down/blocked): reported, not a code failure.
        self.assertIn(completed.returncode, (0, 4),
                      f"stdout:\n{completed.stdout[-4000:]}\nstderr:\n{completed.stderr[-2000:]}")
        if completed.returncode == 4:
            self.assertIn("stuck", completed.stdout.lower())
            print("\nlive verification reported Stuck (portal unavailable); see stdout",
                  file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
