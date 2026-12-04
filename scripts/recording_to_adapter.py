#!/usr/bin/env python3
"""CLI shim for the recording→adapter converter.

The converter lives beside the runner it feeds (`packs/mn/rpa/`), the same way
`scripts/verify_live_adapters.py` calls into that directory.

    python3 scripts/recording_to_adapter.py --recording rec.json --merge packs/mn/rpa/adapters/ramsey_tax.json
"""

import os
import sys

RPA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "packs", "mn", "rpa")
sys.path.insert(0, RPA_DIR)

from recording_converter import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
