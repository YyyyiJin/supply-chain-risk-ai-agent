"""Fetch npm package documents and keep a compact copy of the fields we use.

Full npm documents can be very large (vite's is tens of MB), so only the
fields the system needs are kept: description, keywords, repository, licence,
maintainers, dist-tags, publish times, per-version licence and deprecation,
and the first part of the README (for package embeddings).

Usage:
    python -m pipeline.npm_meta <name> [<name> ...]      # fetch specific packages
    python -m pipeline.npm_meta --from-closures          # every package in data/raw/closures
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import httpx

from pipeline.settings import NPM_REGISTRY, RAW_DIR

NPM_DIR = RAW_DIR / "npm"
README_CHARS = 2000


def _path_for(name: str) -> Path:
    return NPM_DIR / (name.replace("/", "__") + ".json.gz")


def _licence(value) -> str | None:
    """Reduce npm's licence field (string, object or list) to an SPDX-like string."""
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict):
        return _licence(value.get("type"))
    if isinstance(value, list):
        parts = [p for p in (_licence(v) for v in value) if p]
        return " OR ".join(parts) if parts else None
    return None


def compact(doc: dict) -> dict:
    versions = doc.get("versions") or {}
    latest = (doc.get("dist-tags") or {}).get("latest")
    latest_manifest = versions.get(latest, {}) if latest else {}
    repo = doc.get("repository") or latest_manifest.get("repository")
    if isinstance(repo, dict):
        repo = repo.get("url")
    return {
        "name": doc.get("name"),
        "description": doc.get("description") or latest_manifest.get("description"),
        "keywords": doc.get("keywords") or latest_manifest.get("keywords") or [],
        "repository": repo,
        "homepage": doc.get("homepage") or latest_manifest.get("homepage"),
        "license": _licence(doc.get("license") or latest_manifest.get("license")),
        "maintainers": [m.get("name") for m in doc.get("maintainers") or [] if isinstance(m, dict) and m.get("name")],
        "distTags": doc.get("dist-tags") or {},
        "time": doc.get("time") or {},
        "versionLicense": {v: _licence(m.get("license")) for v, m in versions.items()},
        "deprecated": {v: m["deprecated"] for v, m in versions.items() if m.get("deprecated")},
        "readme": (doc.get("readme") or "")[:README_CHARS],
    }


def fetch(client: httpx.Client, name: str, force: bool = False) -> dict | None:
    path = _path_for(name)
    if path.exists() and not force:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    url = f"{NPM_REGISTRY}/{quote(name, safe='@')}"
    for _ in range(3):
        try:
            resp = client.get(url)
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            data = compact(resp.json())
            path.parent.mkdir(parents=True, exist_ok=True)
            with gzip.open(path, "wt", encoding="utf-8") as fh:
                json.dump(data, fh)
            return data
        except (httpx.HTTPError, ValueError) as exc:  # retry transient failures
            err = exc
    print(f"failed {name}: {err}", file=sys.stderr)
    return None


def fetch_many(names: list[str], workers: int = 16) -> dict[str, dict]:
    out: dict[str, dict] = {}
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        with ThreadPoolExecutor(workers) as pool:
            for name, data in zip(names, pool.map(lambda n: fetch(client, n), names)):
                if data:
                    out[name] = data
    return out


def names_from_closures() -> list[str]:
    names: set[str] = set()
    for f in (RAW_DIR / "closures").glob("*/*.json"):
        for node in json.loads(f.read_text())["nodes"]:
            names.add(node["name"])
    return sorted(names)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--from-closures", action="store_true")
    args = ap.parse_args()
    names = names_from_closures() if args.from_closures else args.names
    got = fetch_many(names)
    print(f"npm documents: {len(got)} of {len(names)}")


if __name__ == "__main__":
    main()
