"""Download the OSV npm archive and keep the advisories that name a package
present in any closure (design 6.2 step 1, OSV cleaning).

Output: data/raw/osv/selected.jsonl, one OSV record per line, unchanged.

Usage:
    python -m pipeline.osv_extract [--download]
"""
from __future__ import annotations

import argparse
import json
import zipfile

import httpx

from pipeline.npm_meta import names_from_closures
from pipeline.settings import OSV_NPM_ARCHIVE, RAW_DIR

OSV_DIR = RAW_DIR / "osv"
ARCHIVE = OSV_DIR / "all.zip"
SELECTED = OSV_DIR / "selected.jsonl"


def download() -> None:
    OSV_DIR.mkdir(parents=True, exist_ok=True)
    with httpx.stream("GET", OSV_NPM_ARCHIVE, timeout=600, follow_redirects=True) as resp:
        resp.raise_for_status()
        with open(ARCHIVE, "wb") as fh:
            for chunk in resp.iter_bytes(1 << 20):
                fh.write(chunk)


def extract() -> int:
    names = set(names_from_closures())
    kept = 0
    with zipfile.ZipFile(ARCHIVE) as zf, open(SELECTED, "w", encoding="utf-8") as out:
        for info in zf.infolist():
            if not info.filename.endswith(".json"):
                continue
            rec = json.loads(zf.read(info))
            hit = any(
                (a.get("package") or {}).get("ecosystem") == "npm"
                and (a.get("package") or {}).get("name") in names
                for a in rec.get("affected") or []
            )
            if hit:
                out.write(json.dumps(rec) + "\n")
                kept += 1
    return kept


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", action="store_true", help="re-download the archive")
    args = ap.parse_args()
    if args.download or not ARCHIVE.exists():
        download()
    print(f"OSV records kept: {extract()}")


if __name__ == "__main__":
    main()
