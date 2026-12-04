#!/usr/bin/env python3
"""Check that a release zip contains exactly the intended kit files.

The release workflow builds Title-Agent-Kit.zip with `git archive`, which ships the
whole tracked tree unless `.gitattributes` marks a path `export-ignore`. That means a
committed scratch file can reach users without anyone noticing. This script is the
gate: it fails when the archive has a top-level entry that is not part of the kit, when
a required file is missing, or when anything private or obviously scratch-like slipped
through.

Usage:
    python3 scripts/check_release_archive.py dist/Title-Agent-Kit.zip
    python3 scripts/check_release_archive.py --list     # show what is expected

Exit status is 0 only for a clean archive.
"""

from __future__ import annotations

import fnmatch
import sys
import zipfile
from pathlib import Path

# Everything a title agent receives. Top-level names only: files and directories.
# Repository machinery (.github/), the test suite, the Pages-only files and scratch
# exports are deliberately absent; they are kept in the repo via `export-ignore`.
INTENDED_TOP_LEVEL = (
    "AGENTS.md",
    "CONTRIBUTING.md",
    "HISTORY.md",
    "LICENSE",
    "README.md",
    "TODO.md",
    "config",
    "extension",
    "index.html",
    "packs",
    "recorder",
    "recorder-app",
    "scripts",
    "skills",
    "templates",
    "vendor",
    "worker",
)

# The files the install prompt and the onboarding skill open by name, plus what the
# kit needs to validate itself.
REQUIRED_FILES = (
    "AGENTS.md",
    "README.md",
    "LICENSE",
    "index.html",  # build_coverage.py and promote_coverage.py write its table
    "config/workspace.schema.json",
    "config/workspace.default.json",
    "extension/manifest.json",
    "extension/RECORDING_GUIDE.md",
    "packs/mn/PACK.md",
    "packs/mn/COVERAGE.md",
    "packs/mn/coverage.json",
    "scripts/build_coverage.py",
    "scripts/capture_daemon.py",
    "scripts/validate.py",
    "scripts/check_release_archive.py",
    "recorder/index.html",
    "recorder/recorder.js",
    "skills/onboard-shop/SKILL.md",
    "templates/defect_builder.html",  # an unanchored export-ignore once dropped this
    "worker/issue-worker.js",  # portal-issue relay: code ships, deployment is owner-only
    "worker/README.md",
)

# Never ship working data, local workspace config, VCS metadata or the site.
FORBIDDEN_PREFIXES = ("orders/", "config/workspace.local.json", ".git/", ".github/")
FORBIDDEN_NAMES = (".DS_Store", "Thumbs.db")
FORBIDDEN_PATTERNS = ("chat-*.md", "*.pyc", "__pycache__/*", "*.orig", "*.rej", "*.bak")

EXPLANATION = (
    "Add the path to .gitattributes with `export-ignore` if it belongs in the repo but "
    "not in the kit, or to INTENDED_TOP_LEVEL in scripts/check_release_archive.py if it "
    "is a kit file. Do not publish an archive that just happens to contain the right "
    "files."
)


def top_level(names: list[str]) -> set[str]:
    """The first path component of every archive entry."""
    return {name.split("/", 1)[0] for name in names if name and not name.startswith("/")}


def check(names: list[str]) -> list[str]:
    """Return the problems with an archive's entry list; empty means clean."""
    problems: list[str] = []
    intended = set(INTENDED_TOP_LEVEL)
    present = top_level(names)

    for extra in sorted(present - intended):
        problems.append(
            f"unexpected top-level entry {extra!r} is not part of the kit "
            f"(mark it export-ignore in .gitattributes, or add it to INTENDED_TOP_LEVEL "
            f"if the kit really needs it)"
        )
    for missing in sorted(intended - present):
        problems.append(f"intended top-level entry {missing!r} is missing from the archive")
    for required in REQUIRED_FILES:
        if required not in names:
            problems.append(f"required file {required!r} is missing from the archive")
    for name in names:
        if name.startswith(FORBIDDEN_PREFIXES) or any(
            name == forbidden or name.endswith("/" + forbidden) for forbidden in FORBIDDEN_NAMES
        ):
            problems.append(f"private file {name!r} is in the archive")
        for pattern in FORBIDDEN_PATTERNS:
            if fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch(name, "*/" + pattern):
                problems.append(f"scratch file {name!r} matches {pattern!r}")
    return problems


def check_zip(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
    problems = check(names)
    problems.extend(f"archive contains a wrapper directory: {name!r}" for name in names[:1]
                    if "/" not in name and not name.endswith(".md") and "." not in name)
    return problems


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[1] == "--list":
        print("\n".join(INTENDED_TOP_LEVEL))
        return 0
    if len(argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2

    path = Path(argv[1])
    if not path.is_file():
        print(f"ERROR: {path} does not exist", file=sys.stderr)
        return 2

    problems = check_zip(path)
    if problems:
        print(f"ERROR: {path.name} is not a clean kit archive:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print(EXPLANATION, file=sys.stderr)
        return 1

    with zipfile.ZipFile(path) as archive:
        count = len(archive.namelist())
    print(f"{path.name}: {count} files, all intended, no private or scratch files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
