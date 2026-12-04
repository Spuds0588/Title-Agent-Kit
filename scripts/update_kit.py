#!/usr/bin/env python3
"""No-git install/update helper for Title Agent Kit.

Non-technical users should never touch git. This script fetches a release zip
from GitHub and unpacks it into `app/`, leaving `config/`, `orders/` and
`browser-profile/` untouched.

    python3 scripts/update_kit.py check
    python3 scripts/update_kit.py install            # latest release
    python3 scripts/update_kit.py install --tag v1.0.1
    python3 scripts/update_kit.py apply-zip kit.zip  # offline / testing

Exit codes: 0 up to date or success, 1 update available (check only), 2 error.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone

DEFAULT_REPO = "Spuds0588/Title-Agent-Kit"
PRESERVED = ("config", "orders", "browser-profile")


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_version(text: str) -> tuple[int, ...]:
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    if not match:
        return (0, 0, 0)
    return tuple(int(part) for part in match.groups())


def read_config(root: str) -> dict:
    path = os.path.join(root, "config", "workspace.local.json")
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_versions(root: str, kit_version: str | None = None, maillayer_version: str | None = None) -> None:
    path = os.path.join(root, "config", "workspace.local.json")
    if not os.path.isfile(path):
        return
    config = read_config(root)
    versions = config.setdefault("versions", {})
    if kit_version:
        versions["kit_version"] = kit_version
    if maillayer_version:
        versions["maillayer_version"] = maillayer_version
    versions["last_update_check_utc"] = utc_now()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(config, handle, indent=2)
        handle.write("\n")
    os.replace(tmp, path)


def fetch_json(url: str, timeout: int = 20):
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "title-agent-kit"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_bytes(url: str, timeout: int = 60) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "title-agent-kit"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def latest_release(repo: str) -> dict:
    try:
        return fetch_json(f"https://api.github.com/repos/{repo}/releases/latest")
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise SystemExit(f"{repo} has no published releases yet.") from error
        raise


def safe_extract(zip_path: str, destination: str) -> list[str]:
    """Extract while refusing absolute paths, `..`, and symlinks."""
    written: list[str] = []
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.infolist():
            name = member.filename
            if name.endswith("/"):
                continue
            if name.startswith("/") or ".." in name.split("/") or re.match(r"^[A-Za-z]:", name):
                raise SystemExit(f"refusing unsafe path in archive: {name}")
            if (member.external_attr >> 16) & 0o170000 == 0o120000:
                raise SystemExit(f"refusing symlink in archive: {name}")
            target = os.path.join(destination, name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with archive.open(member) as source, open(target, "wb") as handle:
                shutil.copyfileobj(source, handle)
            written.append(name)
    return written


def flatten_single_root(directory: str) -> str:
    """GitHub zips wrap everything in one folder; strip it."""
    entries = [e for e in os.listdir(directory) if not e.startswith("__MACOSX")]
    if len(entries) == 1 and os.path.isdir(os.path.join(directory, entries[0])):
        return os.path.join(directory, entries[0])
    return directory


def install_from_zip(root: str, zip_path: str, kit_version: str | None = None) -> dict:
    app_dir = os.path.join(root, "app")
    staging = tempfile.mkdtemp(prefix="tak-staging-")
    try:
        safe_extract(zip_path, staging)
        source = flatten_single_root(staging)
        clobbered = []
        for name in os.listdir(source):
            if name in PRESERVED:
                clobbered.append(name)
                continue
            target = os.path.join(app_dir, name)
            if os.path.isdir(os.path.join(source, name)):
                if os.path.isdir(target):
                    shutil.rmtree(target)
                shutil.copytree(os.path.join(source, name), target)
            else:
                os.makedirs(app_dir, exist_ok=True)
                shutil.copy2(os.path.join(source, name), target)
        for name in PRESERVED:
            if name in clobbered:
                # A release should never ship these; make the refusal visible.
                print(f"note: skipped '{name}/' from the release (preserved on disk)", file=sys.stderr)
        maillayer = os.path.join(app_dir, "vendor", "maillayer.js")
        maillayer_version = None
        if os.path.isfile(maillayer):
            with open(maillayer, "r", encoding="utf-8") as handle:
                match = re.search(r"@version\s+(\d+\.\d+\.\d+)", handle.read(400))
                maillayer_version = match.group(1) if match else None
        write_versions(root, kit_version, maillayer_version)
        return {"installed_to": app_dir, "kit_version": kit_version,
                "maillayer_version": maillayer_version}
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def release_zip_url(release: dict) -> str:
    for asset in release.get("assets", []):
        if asset.get("name", "").endswith(".zip"):
            return asset["browser_download_url"]
    return release.get("zipball_url", "")


def cmd_check(root: str, repo: str) -> int:
    config = read_config(root)
    current = config.get("versions", {}).get("kit_version", "0.0.0")
    release = latest_release(repo)
    remote = release.get("tag_name", "")
    print(json.dumps({
        "installed": current,
        "latest": remote,
        "update_available": parse_version(remote) > parse_version(current),
        "published": release.get("published_at"),
        "notes_url": release.get("html_url"),
        "checked_utc": utc_now(),
    }, indent=2))
    write_versions(root)
    return 1 if parse_version(remote) > parse_version(current) else 0


def cmd_install(root: str, repo: str, tag: str | None) -> int:
    if tag:
        release = fetch_json(f"https://api.github.com/repos/{repo}/releases/tags/{tag}")
    else:
        release = latest_release(repo)
    url = release_zip_url(release)
    if not url:
        print("release has no downloadable zip", file=sys.stderr)
        return 2
    print(f"downloading {release.get('tag_name')} …", file=sys.stderr)
    payload = fetch_bytes(url)
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as handle:
        handle.write(payload)
        path = handle.name
    try:
        result = install_from_zip(root, path, release.get("tag_name"))
    finally:
        os.unlink(path)
    print(json.dumps(result, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install or update Title Agent Kit without git")
    parser.add_argument("--root", default=".")
    parser.add_argument("--repo", default=DEFAULT_REPO)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    p = sub.add_parser("install")
    p.add_argument("--tag", default=None)
    p = sub.add_parser("apply-zip")
    p.add_argument("zip")
    p.add_argument("--tag", default=None)
    args = parser.parse_args(argv)

    root = os.path.abspath(args.root)
    if args.command == "check":
        return cmd_check(root, args.repo)
    if args.command == "install":
        return cmd_install(root, args.repo, args.tag)
    if args.command == "apply-zip":
        print(json.dumps(install_from_zip(root, args.zip, args.tag), indent=2))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
