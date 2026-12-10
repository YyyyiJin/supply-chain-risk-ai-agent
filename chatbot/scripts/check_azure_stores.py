"""Read-only smoke test of the chatbot against the live Azure stores, with the settings in .env.

    cd chatbot && .venv/bin/pip install -r requirements-azure.txt
    .venv/bin/python scripts/check_azure_stores.py

It builds the same stores the app builds (RELATIONAL_BACKEND / DOCUMENT_BACKEND / GRAPH_BACKEND), runs a
few reads on each and the design's worked example (GHSA-67mh-4wv8-2f99 through vite -> esbuild) end to
end. Nothing is written; keys are never printed.
"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("LLM_PROVIDER", "none")

from app.config import settings  # noqa: E402
from app.datasources.factory import build_stores  # noqa: E402

ESBUILD = "GHSA-67mh-4wv8-2f99"


def step(name, fn):
    t = time.time()
    try:
        out = fn()
        print(f"OK    {name} ({time.time() - t:.1f}s): {out}")
        return out
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  {name} ({time.time() - t:.1f}s): {type(exc).__name__}: {exc}")
        return None


def main() -> int:
    print(f"backends: relational={settings.relational_backend} documents={settings.document_backend} "
          f"graph={settings.graph_backend}")
    stores = step("build stores", lambda: build_stores(settings))
    if not stores:
        return 1
    rel, docs, graph = stores.relational, stores.documents, stores.graph
    snaps = step("live snapshots", lambda: [(s.label, s.snapshot_type, s.as_of_date) for s in rel.live_snapshots()])
    step("applications", lambda: len(rel.applications()))
    step("advisory facts", lambda: {k: v.severity for k, v in rel.advisory_facts([ESBUILD]).items()})
    step("cosmos advisory()", lambda: {k: (docs.advisory(ESBUILD) or {}).get(k) and "yes"
                                       for k in ("osvId", "aliases", "details", "packages")})
    step("cosmos alias lookup", lambda: docs.advisories_for_alias("CVE-2025-23081") or "none (alias may differ)")
    step("cosmos advisories_for_package(esbuild)", lambda: docs.advisories_for_package("esbuild"))
    step("cosmos hybrid search", lambda: [h.key for h in docs.search_advisories("prototype pollution", top=5)])
    step("cosmos package search", lambda: [h.key for h in docs.search_packages("date formatting", top=5)])
    if snaps:
        base = "BASE" if any(s[0] == "BASE" for s in snaps) else snaps[0][0]
        step(f"graph parents of esbuild@0.21.5 in {base}", lambda: graph.parents("npm:esbuild@0.21.5", base)[:5])
        step(f"graph paths vite -> esbuild@0.21.5 in {base}",
             lambda: [" -> ".join(s.version_key for s in p.steps)
                      for p in graph.paths("vite", base, "npm:esbuild@0.21.5", limit=2)])

    from app.chatbot.engine import Engine

    engine = step("engine start", lambda: Engine(stores, settings.default_snapshot))
    if engine:
        ev = step("worked example", lambda: engine.answer_evidence(
            f"My project uses vite 5.4.9. Does {ESBUILD} affect me?"))
        if ev:
            for r in ev.get("results", [])[:1]:
                for a in r.get("exposedApplications", [])[:3]:
                    for av in a["affectedVersions"][:1]:
                        paths = [p["text"] for p in av.get("paths", [])]
                        print(f"      {a['application']}@{a['appVersion']} ({a['snapshot']}): {av['versionKey']} "
                              f"fixed {av['fixedVersion']}; paths {paths}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
