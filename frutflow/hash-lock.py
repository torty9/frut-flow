#!/usr/bin/env python3
"""Add (or refresh) sha256 hashes in requirements.lock so pip installs it in
--require-hashes mode: a tampered or swapped download then fails the install
instead of running.

Usage, after editing the exact pins (e.g. from `pip freeze`):
    python3 hash-lock.py [requirements.lock]

For each `name==version` line it asks PyPI's JSON API for that release and
records the hash of EVERY file in it (all wheels plus the sdist), so the lock
stays valid on any Mac and Python that pip may pick a wheel for. Comment lines
(including the `# python: X.Y` line run.sh reads) are kept as they are.
Standard library only; needs network access to pypi.org.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path


def release_hashes(name: str, version: str) -> list[str]:
    url = f"https://pypi.org/pypi/{name}/{version}/json"
    with urllib.request.urlopen(url, timeout=60) as resp:
        files = json.load(resp)["urls"]
    hashes = sorted({f["digests"]["sha256"] for f in files})
    if not hashes:
        raise SystemExit(f"{name}=={version}: PyPI lists no files for this release")
    return hashes


def main() -> None:
    lock = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name("requirements.lock"))
    out: list[str] = []
    for raw in lock.read_text().splitlines():
        line = raw.strip()
        if line.startswith("--hash="):
            continue                       # old hashes: regenerated below
        if not line or line.startswith("#"):
            out.append(raw)
            continue
        pin = line.rstrip("\\").strip()
        name, sep, version = pin.partition("==")
        if not sep:
            raise SystemExit(f"not an exact pin: {pin!r}")
        hashes = release_hashes(name, version)
        out.append(f"{pin} \\")
        out.extend(f"    --hash=sha256:{h}" + (" \\" if i < len(hashes) - 1 else "")
                   for i, h in enumerate(hashes))
        print(f"{pin}: {len(hashes)} files", file=sys.stderr)
    lock.write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
