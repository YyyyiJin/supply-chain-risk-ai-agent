"""Resolve the dependency closure of every seed application for every snapshot.

The design document uses deps.dev for resolved closures. This offline build
resolves them with npm itself instead (`npm install --package-lock-only`),
which is what a user installing the application would get. For dated
snapshots `--before <cutoff>` makes npm ignore versions published later, so
old trees are resolved as they were on that date.

Output: data/raw/closures/<SNAPSHOT>/<app>.json with the same shape as a
deps.dev :dependencies response after cleaning (design 6.2 step 1):
    {"application", "version", "snapshot", "cutoff",
     "nodes": [{"name", "version", "relation", "bundled"}],
     "edges": [{"from", "to", "requirement", "type"}]}   # from/to are versionKeys

Usage:
    python -m pipeline.resolve_closures [--snapshots BASE CUR ...] [--workers 4]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from packaging.version import InvalidVersion, Version

from pipeline import npm_meta
from pipeline.settings import RAW_DIR, SEEDS, SNAPSHOTS, version_key

CLOSURE_DIR = RAW_DIR / "closures"


def week_label(day: dt.date) -> str:
    year, week, _ = day.isocalendar()
    return f"W{year}_{week:02d}"


def resolved_snapshots(today: dt.date | None = None) -> list[dict]:
    """Return the snapshot list with the weekly snapshot's code and cutoff filled in."""
    today = today or dt.date.today()
    out = []
    for snap in SNAPSHOTS:
        snap = dict(snap)
        if snap["kind"] == "WEEKLY":
            snap["code"] = week_label(today)
            snap["cutoff"] = today.isoformat()
        out.append(snap)
    return out


def _is_stable(v: str) -> bool:
    try:
        parsed = Version(v)
    except InvalidVersion:
        return False
    return not parsed.is_prerelease and "-" not in v


def seed_version_at(meta: dict, cutoff: str) -> str | None:
    """Highest stable version of a seed published on or before the cutoff date."""
    times = meta.get("time", {})
    candidates = [
        v for v, t in times.items()
        if v not in ("created", "modified") and _is_stable(v) and t[:10] <= cutoff
    ]
    if not candidates:
        return None
    return max(candidates, key=Version)


def _lock_name(path: str, entry: dict) -> str:
    # An aliased install keeps the real name in "name"; otherwise it is the
    # last node_modules segment of the path.
    if entry.get("name"):
        return entry["name"]
    return path.rsplit("node_modules/", 1)[-1]


def _resolve_dep(packages: dict, from_path: str, dep: str) -> str | None:
    """Node's module lookup: walk up the node_modules chain from from_path."""
    base = from_path
    while True:
        candidate = f"{base}/node_modules/{dep}" if base else f"node_modules/{dep}"
        if candidate in packages:
            return candidate
        if not base:
            return None
        idx = base.rfind("/node_modules/")
        base = base[:idx] if idx >= 0 else ""


def parse_lockfile(lock: dict, app: str) -> tuple[list[dict], list[dict]]:
    packages = {k: v for k, v in lock["packages"].items() if k}
    root_path = _resolve_dep(packages, "", app)
    if root_path is None:
        raise RuntimeError(f"{app} missing from lockfile")

    nodes: dict[str, dict] = {}
    edges: dict[tuple[str, str], dict] = {}
    # Breadth-first walk from the seed so only its own closure is kept.
    queue = [(root_path, 0)]
    seen_paths = {root_path}
    while queue:
        path, depth = queue.pop(0)
        entry = packages[path]
        name, version = _lock_name(path, entry), entry.get("version")
        if not version:
            continue
        key = version_key(name, version)
        relation = "SELF" if depth == 0 else ("DIRECT" if depth == 1 else "INDIRECT")
        node = nodes.get(key)
        if node is None:
            nodes[key] = {"name": name, "version": version, "relation": relation,
                          "bundled": bool(entry.get("inBundle"))}
        elif relation == "DIRECT" and node["relation"] == "INDIRECT":
            node["relation"] = "DIRECT"

        peer_meta = entry.get("peerDependenciesMeta") or {}
        dep_sets = [
            ("prod", entry.get("dependencies") or {}),
            ("optional", entry.get("optionalDependencies") or {}),
            ("peer", {k: v for k, v in (entry.get("peerDependencies") or {}).items()}),
        ]
        for dep_type, deps in dep_sets:
            for dep, requirement in deps.items():
                child_path = _resolve_dep(packages, path, dep)
                if child_path is None:
                    # Optional peers that are not installed, or optional
                    # dependencies skipped by npm, have no node.
                    continue
                edge_type = dep_type
                if dep_type == "peer" and peer_meta.get(dep, {}).get("optional"):
                    edge_type = "peerOptional"
                child = packages[child_path]
                if not child.get("version"):
                    continue
                child_key = version_key(_lock_name(child_path, child), child["version"])
                if child_key == key:
                    continue
                edges.setdefault((key, child_key), {"from": key, "to": child_key,
                                                    "requirement": requirement, "type": edge_type})
                if child_path not in seen_paths:
                    seen_paths.add(child_path)
                    queue.append((child_path, depth + 1))
    return list(nodes.values()), list(edges.values())


def resolve_one(app: str, version: str, snap: dict, npm_cache: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        (tmpdir / "package.json").write_text(json.dumps(
            {"name": "scri-seed-root", "version": "0.0.0", "private": True,
             "dependencies": {app: version}}))
        cmd = ["npm", "install", "--package-lock-only", "--ignore-scripts", "--no-audit",
               "--no-fund", "--loglevel=error", f"--cache={npm_cache}"]
        if snap["kind"] != "WEEKLY":
            # npm treats --before as a timestamp; use the end of the cutoff day.
            cmd.append(f"--before={snap['cutoff']}T23:59:59Z")
        proc = subprocess.run(cmd, cwd=tmpdir, capture_output=True, text=True, timeout=900)
        if proc.returncode != 0 and (snap["kind"] != "WEEKLY"):
            # Some old trees have unsatisfiable peers; retry the npm 6 way.
            proc = subprocess.run(cmd + ["--legacy-peer-deps"], cwd=tmpdir,
                                  capture_output=True, text=True, timeout=900)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr[-2000:])
        lock = json.loads((tmpdir / "package-lock.json").read_text())
    nodes, edges = parse_lockfile(lock, app)
    selfs = [n for n in nodes if n["relation"] == "SELF"]
    if len(selfs) != 1:  # rule 7: exactly one SELF node
        raise RuntimeError(f"{app}: expected one SELF node, found {len(selfs)}")
    return {"application": app, "version": version, "snapshot": snap["code"],
            "cutoff": snap["cutoff"], "resolver": "npm --package-lock-only",
            "nodes": nodes, "edges": edges}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshots", nargs="*")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    if not shutil.which("npm"):
        sys.exit("npm is required to resolve closures")

    snaps = resolved_snapshots()
    if args.snapshots:
        snaps = [s for s in snaps if s["code"] in args.snapshots or s["kind"] in args.snapshots]
    seed_meta = npm_meta.fetch_many([name for name, _, _ in SEEDS])
    npm_cache = RAW_DIR / "npm-cache"

    jobs = []
    for snap in snaps:
        for app, pinned, _ in SEEDS:
            if snap["kind"] == "BASE":
                version = pinned
            elif snap["kind"] == "WEEKLY":
                # The newest version: the "latest" tag unless it is a prerelease.
                version = seed_meta[app]["distTags"].get("latest")
                if not version or not _is_stable(version):
                    version = seed_version_at(seed_meta[app], snap["cutoff"])
            else:
                version = seed_version_at(seed_meta[app], snap["cutoff"])
            if not version:
                print(f"skip {app} in {snap['code']}: no version yet")
                continue
            out = CLOSURE_DIR / snap["code"] / (app.replace("/", "__") + ".json")
            if out.exists() and not args.force:
                continue
            jobs.append((app, version, snap, out))

    def run(job):
        app, version, snap, out = job
        try:
            data = resolve_one(app, version, snap, npm_cache)
        except Exception as exc:  # report and continue with the other seeds
            return f"FAIL {snap['code']} {app}@{version}: {exc}"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data))
        return f"ok   {snap['code']} {app}@{version}: {len(data['nodes'])} nodes, {len(data['edges'])} edges"

    with ThreadPoolExecutor(args.workers) as pool:
        for line in pool.map(run, jobs):
            print(line, flush=True)
    CLOSURE_DIR.mkdir(parents=True, exist_ok=True)
    (CLOSURE_DIR / "snapshots.json").write_text(json.dumps(resolved_snapshots(), indent=2))


if __name__ == "__main__":
    main()
