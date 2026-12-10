"""The GraphRAG pipeline (design section 6.4).

  1. Find the advisory   - DocumentStore: id/alias lookup or hybrid search
  2. Walk the graph      - RelationalStore closure membership + GraphStore paths
  3. Add the facts       - RelationalStore: severity, CVSS, fixed version, dates
  4. Write the answer    - answer.py (language model, or a structured answer)

This module does steps 1 to 3 and returns an `evidence` dict. Every figure in
an answer comes from that dict, so answers stay traceable to their sources.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

from app import semver
from app.chatbot.parse import STOPWORDS, ParsedQuestion, parse_question
from app.datasources.base import AffectedVersion, ClosureHit
from app.datasources.factory import Stores

SEVERITY_ORDER = {"CRITICAL": 4, "HIGH": 3, "MODERATE": 2, "LOW": 1, "UNKNOWN": 0}
MAX_DETAILED = 8          # advisories expanded with paths in one answer
UNMAINTAINED_DAYS = 730   # "no release in 24 months" (design F4)


def name_of(version_key: str) -> str:
    return version_key.removeprefix("npm:").rsplit("@", 1)[0]


def ver_of(version_key: str) -> str:
    return version_key.rsplit("@", 1)[1]


def osv_url(osv_id: str) -> str:
    return f"https://osv.dev/vulnerability/{osv_id}"


class Engine:
    def __init__(self, stores: Stores, default_snapshot: str | None = None):
        self.rel, self.docs, self.graph = stores.relational, stores.documents, stores.graph
        # Optional callable(text) -> English keywords, used to search non-English questions.
        self.query_translator = None
        self._configured_snapshot = default_snapshot
        self.reload_metadata()

    def reload_metadata(self) -> None:
        """(Re)read what is cached in memory: live snapshots, applications, package and maintainer
        names. Called at start-up and periodically by main.py, so a new weekly snapshot or a new
        application in Azure shows up without a restart. Everything is read first and swapped in
        at the end, so a failed read leaves the previous values in place."""
        snapshots = self.rel.live_snapshots()
        if not snapshots:
            raise RuntimeError("no live snapshot in the Snapshot table")
        weekly = [s.label for s in snapshots if s.snapshot_type == "WEEKLY"]
        labels = {s.label for s in snapshots}
        configured = self._configured_snapshot if self._configured_snapshot in labels else None
        apps = {a.name: a for a in self.rel.applications()}
        package_names = set(self.rel.package_names())
        try:
            maintainers = {m.lower() for m in self.rel.maintainer_names()}
        except AttributeError:
            maintainers = set()
        self.snapshots = snapshots
        self.snapshot_by_label = {s.label: s for s in snapshots}
        self.default_snapshot = configured or (weekly[-1] if weekly else snapshots[-1].label)
        self.apps, self.package_names, self.maintainers = apps, package_names, maintainers

    # ================================================================ entry point
    def answer_evidence(self, question: str, my_tools: dict[str, str | None] | None = None,
                        snapshot: str | None = None) -> dict:
        q = parse_question(question, list(self.apps), self.package_names, self.maintainers)
        # Tools the user selected in the UI act as a filter (design "Suggested: filter by the user's tools").
        for app, ver in (my_tools or {}).items():
            if app in self.apps and app not in q.apps:
                q.apps[app] = ver or None
        if snapshot and snapshot in self.snapshot_by_label:
            q.snapshot = snapshot
        if q.snapshot and q.snapshot not in self.snapshot_by_label:
            q.snapshot = None
        if q.intent == "search" and q.apps and my_tools and not any(
                a.lower() in question.lower() for a in q.apps):
            q.intent = "search"  # filter only; keep searching by meaning
        evidence = self.run(q)
        evidence["question"] = question
        return evidence

    def run(self, q: ParsedQuestion) -> dict:
        """Run one lookup for an already-parsed question.

        The fixed pipeline (answer_evidence) and the agent tools (tools.py) both
        end here, so the two modes return the same evidence for the same lookup.
        """
        evidence = getattr(self, f"_{q.intent}")(q)
        evidence["intent"] = q.intent
        evidence["question"] = q.text
        evidence["parsed"] = {"advisoryIds": q.advisory_ids, "apps": q.apps, "packages": q.packages,
                              "snapshot": q.snapshot, "maintainer": q.maintainer}
        return evidence

    # ================================================================ helpers
    def _app_snapshot(self, app: str, version: str | None, fallback: str) -> dict:
        """Pick the snapshot whose root version of `app` matches the user's version."""
        versions = self.apps[app].versions
        if not version:
            return {"snapshot": fallback, "version": versions.get(fallback), "exact": None}
        exact = [lbl for lbl, v in versions.items() if v == version]
        if exact:
            pref = fallback if fallback in exact else exact[0]
            return {"snapshot": pref, "version": version, "exact": True}
        prefix = [(lbl, v) for lbl, v in versions.items() if v.startswith(version + ".") or v == version]
        if prefix:
            lbl, v = max(prefix, key=lambda kv: semver.parse(kv[1]) or semver.SemVer("0.0.0"))
            return {"snapshot": lbl, "version": v, "exact": False, "asked": version}
        # Not covered: use the closest covered version as the typical tree.
        parts = (version.split("-")[0].split(".") + ["0", "0"])[:3]
        target = semver.parse(".".join(parts))
        best = None
        for lbl, v in versions.items():
            pv = semver.parse(v)
            if target and pv:
                dist = abs(pv.major - target.major) * 1e6 + abs(pv.minor - target.minor) * 1e3 + abs(
                    pv.patch - target.patch)
                if best is None or dist < best[0]:
                    best = (dist, lbl, v)
        lbl, v = (best[1], best[2]) if best else (fallback, versions.get(fallback))
        return {"snapshot": lbl, "version": v, "exact": False, "asked": version}

    def _facts(self, osv_ids: list[str]) -> dict[str, dict]:
        out = {}
        facts = self.rel.advisory_facts(osv_ids)
        prefetch = getattr(self.docs, "prefetch_advisories", None)
        if prefetch:   # Cosmos: read the uncached documents in parallel, not one after another
            prefetch(list(facts))
        for osv, f in facts.items():
            doc = self.docs.advisory(osv) or {}
            out[osv] = {
                "osvId": osv, "summary": f.summary, "severity": f.severity, "cvssScore": f.cvss_score,
                "cvssVector": f.cvss_vector, "published": f.published_at, "modified": f.modified_at,
                "withdrawn": f.withdrawn_at, "cwe": f.cwe_ids, "aliases": doc.get("aliases", []),
                "packages": doc.get("packages", []), "url": osv_url(osv),
                "details": (doc.get("details") or "")[:1200],
            }
        return out

    def _fix_verdict(self, path_steps: list[dict], fixed: str | None, app: str) -> dict:
        """Can the fix be reached without upgrading a parent? (design section D)."""
        vuln = path_steps[-1]
        pkg = name_of(vuln["versionKey"])
        if not fixed:
            return {"verdict": "NO_FIX", "decision": "Replace the package or accept and monitor",
                    "explanation": f"No fixed version of {pkg} has been published for this advisory."}
        if len(path_steps) == 1:
            return {"verdict": "UPGRADE_APP", "decision": "Upgrade ourselves",
                    "explanation": f"The application itself is affected; upgrade {app} to {fixed} or later."}
        req = vuln.get("requirement")
        parent = path_steps[-2]["versionKey"].removeprefix("npm:")
        if req and semver.satisfies(fixed, req):
            return {"verdict": "REFRESH_LOCKFILE", "decision": "Upgrade ourselves",
                    "blockingParent": None, "requirement": req,
                    "explanation": f"{parent} asks for {pkg}@\"{req}\", which allows the fixed version {fixed}. "
                                   f"Refreshing the lockfile (or `npm update {pkg}`) pulls it in."}
        if len(path_steps) == 2:
            return {"verdict": "WAIT_FOR_APP", "decision": "Wait for upstream",
                    "blockingParent": parent, "requirement": req,
                    "explanation": f"{parent} pins {pkg}@\"{req}\", which does not allow {fixed}. Upgrading {pkg} "
                                   f"on its own will not work; wait for a {app} release that depends on {pkg} "
                                   f">= {fixed}, or force it with npm \"overrides\" at your own risk."}
        return {"verdict": "WAIT_FOR_PARENT", "decision": "Wait for upstream",
                "blockingParent": parent, "requirement": req,
                "explanation": f"{parent} requires {pkg}@\"{req}\", which does not allow {fixed}. The fix arrives "
                               f"only when {name_of('npm:' + parent)} (and the packages above it) upgrade."}

    PATH_LIMIT = 2
    PATH_APPS = 12   # _impact resolves paths for at most this many applications per advisory

    def _paths(self, app: str, snapshot: str, version_key: str, limit: int = PATH_LIMIT) -> list[dict]:
        out = []
        for p in self.graph.paths(app, snapshot, version_key, limit=limit):
            out.append({"text": p.text(), "depth": len(p.steps) - 1,
                        "steps": [{"versionKey": s.version_key, "requirement": s.requirement} for s in p.steps]})
        return out

    def _min_safe_app_versions(self, osv_id: str, app: str, current: str | None) -> dict | None:
        """Smallest covered version of `app` above `current` whose closure is no longer affected."""
        affected_keys = [a.version_key for a in self.rel.affected_versions([osv_id])]
        labels = list(self.snapshot_by_label)
        exposed = {(h.application, h.snapshot) for h in self.rel.closure_hits(affected_keys, labels)}
        cur = semver.parse(current) if current else None
        candidates = []
        for lbl, ver in self.apps[app].versions.items():
            pv = semver.parse(ver)
            if pv is None or (app, lbl) in exposed:
                continue
            if cur is None or pv > cur:
                candidates.append((pv, ver, lbl))
        if not candidates:
            return None
        pv, ver, lbl = min(candidates)
        return {"application": app, "version": ver, "snapshot": lbl,
                "note": f"{app}@{ver} (snapshot {lbl}) is the lowest covered version whose tree no longer "
                        f"contains an affected version. Versions in between were not resolved."}

    def _exposed_hits(self, osv: str, by_osv: dict, app_filter: dict, targets: dict, snapshots: list[str]):
        """(closure hits in every live snapshot, the hits in the snapshots asked about) for one advisory."""
        keys = [a.version_key for a in by_osv.get(osv, [])]
        hits = self.rel.closure_hits(keys, list(self.snapshot_by_label))
        exposed = []
        for h in hits:
            if app_filter:
                t = targets.get(h.application)
                if not t or h.snapshot != t["snapshot"]:
                    continue
            elif h.snapshot not in snapshots:
                continue
            exposed.append(h)
        return hits, exposed

    def _impact(self, osv_ids: list[str], app_filter: dict[str, str | None], default_snapshot: str,
                detail_limit: int = MAX_DETAILED) -> dict:
        """Reverse impact of advisories: affected versions -> applications -> paths -> fix verdicts."""
        facts = self._facts(osv_ids)
        affected = self.rel.affected_versions(osv_ids)
        by_osv: dict[str, list[AffectedVersion]] = defaultdict(list)
        for a in affected:
            by_osv[a.osv_id].append(a)

        targets: dict[str, dict] = {}
        for app, ver in app_filter.items():
            targets[app] = self._app_snapshot(app, ver, default_snapshot)
        snapshots = sorted({t["snapshot"] for t in targets.values()} or {default_snapshot})

        results = []
        exposed_by_osv = {}
        path_requests = []
        for osv in osv_ids[:detail_limit]:
            exposed_by_osv[osv] = self._exposed_hits(osv, by_osv, app_filter, targets, snapshots)
            seen = set()
            for h in exposed_by_osv[osv][1]:
                seen.add((h.application, h.snapshot))
                if len(seen) <= self.PATH_APPS:
                    path_requests.append((h.application, h.snapshot, h.version_key, self.PATH_LIMIT))
        prefetch = getattr(self.graph, "prefetch_paths", None)
        if prefetch and path_requests:   # Gremlin: walk the uncached paths in parallel
            prefetch(path_requests)
        for osv in osv_ids:
            keys = [a.version_key for a in by_osv.get(osv, [])]
            fixed_by_key = {a.version_key: a for a in by_osv.get(osv, [])}
            hits, exposed = exposed_by_osv.get(osv) or self._exposed_hits(osv, by_osv, app_filter, targets, snapshots)
            # Exposure in every live snapshot, for the "time travel" summary.
            per_snapshot: dict[str, set[str]] = defaultdict(set)
            for h in hits:
                per_snapshot[h.snapshot].add(f"{h.application}@{h.app_version}")
            apps_seen: dict[tuple, dict] = {}
            for h in exposed:
                k = (h.application, h.snapshot)
                entry = apps_seen.setdefault(k, {"application": h.application, "appVersion": h.app_version,
                                                 "snapshot": h.snapshot, "affectedVersions": []})
                a = fixed_by_key[h.version_key]
                paths = self._paths(h.application, h.snapshot, h.version_key) if len(apps_seen) <= self.PATH_APPS else []
                verdict = self._fix_verdict(paths[0]["steps"], a.fixed_version, h.application) if paths else None
                entry["affectedVersions"].append({
                    "versionKey": h.version_key, "relation": h.relation, "fixedVersion": a.fixed_version,
                    "fixPublishedAt": a.fix_published_at, "paths": paths, "fix": verdict,
                    "confirmCommand": f"npm ls {name_of(h.version_key)}"})
            exposed_apps = list(apps_seen.values())
            for e in exposed_apps:
                e["minimumSafeUpgrade"] = self._min_safe_app_versions(osv, e["application"], e["appVersion"])
            not_exposed = [
                {"application": app, "appVersion": t.get("version"), "snapshot": t["snapshot"]}
                for app, t in targets.items() if not any(e["application"] == app for e in exposed_apps)]
            results.append({
                "advisory": facts.get(osv, {"osvId": osv, "url": osv_url(osv)}),
                "affectedStoredVersions": sorted(keys),
                "fixes": _fix_summary(by_osv.get(osv, [])),
                "exposedApplications": exposed_apps,
                "notExposed": not_exposed,
                "exposureBySnapshot": {lbl: sorted(v) for lbl, v in sorted(per_snapshot.items())},
            })
            if len(results) >= detail_limit:
                break
        return {"snapshots": snapshots, "targets": targets, "results": results,
                "snapshotInfo": {s: vars(self.snapshot_by_label[s]) for s in snapshots}}

    # ================================================================ intents
    def _advisory(self, q: ParsedQuestion) -> dict:
        ids: list[str] = []
        unknown = []
        for raw in q.advisory_ids:
            found = self.rel.find_advisory_ids(raw) or self.docs.advisories_for_alias(raw)
            ids += [i for i in found if i not in ids]
            if not found:
                unknown.append(raw)
        default = q.snapshot or self.default_snapshot
        ev = self._impact(ids, q.apps, default)
        ev["unknownAdvisories"] = unknown
        return ev

    def _app(self, q: ParsedQuestion) -> dict:
        default = q.snapshot or self.default_snapshot
        apps = []
        for app, ver in q.apps.items():
            t = self._app_snapshot(app, ver, default)
            exposures = self.rel.app_exposures(app, t["snapshot"])
            osv_ids = sorted({a.osv_id for a, _ in exposures})
            facts = self._facts(osv_ids)
            osv_ids.sort(key=lambda o: (-SEVERITY_ORDER.get(facts.get(o, {}).get("severity"), 0), o))
            impact = self._impact(osv_ids[:MAX_DETAILED], {app: t.get("version")}, t["snapshot"])
            apps.append({
                "application": app, "target": t,
                "advisoryCount": len(osv_ids),
                "bySeverity": _count(facts[o]["severity"] for o in osv_ids if o in facts),
                "advisories": [{"osvId": o, "severity": facts.get(o, {}).get("severity"),
                                "summary": facts.get(o, {}).get("summary"),
                                "versions": sorted({a.version_key for a, _ in exposures if a.osv_id == o})}
                               for o in osv_ids],
                "detailed": impact["results"],
                "coveredVersions": self.apps[app].versions,
            })
        return {"applications": apps}

    def _package(self, q: ParsedQuestion) -> dict:
        default = q.snapshot or self.default_snapshot
        out = []
        for name, ver in q.packages.items():
            pkey = f"npm:{name}"
            facts = self.rel.package_facts([pkey]).get(pkey)
            stored = self.rel.package_versions(pkey)
            keys = [f"{pkey}@{v}" for v, _ in stored if not ver or v == ver or v.startswith(ver + ".")]
            hits = self.rel.closure_hits(keys, [default])
            if q.apps:
                hits = [h for h in hits if h.application in q.apps]
            osv_ids = sorted({a.osv_id for a in self._affected_for_keys(keys)})
            adv = self._facts(osv_ids)
            active = [o for o in osv_ids if not adv.get(o, {}).get("withdrawn")]
            impact = self._impact(active[:MAX_DETAILED], {a: v for a, v in q.apps.items()}, default) if active else None
            paths = []
            for h in hits[:10]:
                paths += [dict(p, application=h.application) for p in self._paths(h.application, h.snapshot,
                                                                                  h.version_key, 1)]
            out.append({
                "package": name, "askedVersion": ver, "facts": vars(facts) if facts else None,
                "maintenance": self._maintenance(pkey),
                "usedBy": [vars(h) for h in hits], "paths": paths,
                "advisories": [{"osvId": o, "severity": adv[o]["severity"], "summary": adv[o]["summary"]}
                               for o in active if o in adv],
                "impact": impact["results"] if impact else [],
                "snapshot": default,
            })
        return {"packages": out}

    def _affected_for_keys(self, version_keys: list[str]) -> list[AffectedVersion]:
        osv_ids = set()
        for n in sorted({name_of(k) for k in version_keys}):
            osv_ids.update(self.docs.advisories_for_package(n))
        wanted = set(version_keys)
        return [a for a in self.rel.affected_versions(sorted(osv_ids)) if a.version_key in wanted]

    def _maintenance(self, package_key: str) -> dict:
        facts = self.rel.package_facts([package_key]).get(package_key)
        doc = self.docs.package(package_key) or {}
        last = (facts.last_published_at if facts else None) or doc.get("lastPublished")
        days = None
        if last:
            try:
                when = last if isinstance(last, dt.datetime) else dt.datetime.fromisoformat(
                    str(last).replace("Z", "+00:00"))
                if when.tzinfo is None:  # Azure SQL datetime2 columns come back without a time zone (UTC)
                    when = when.replace(tzinfo=dt.timezone.utc)
                days = (dt.datetime.now(dt.timezone.utc) - when).days
            except ValueError:
                pass
        maint = facts.maintainers if facts else doc.get("maintainers", [])
        return {"lastPublished": last, "daysSinceLastRelease": days, "maintainerCount": len(maint),
                # Local docs carry deprecatedLatest; the Cosmos package documents have no such field,
                # only isUnmaintained (D's transform), which is reported separately.
                "maintainers": maint, "deprecated": doc.get("deprecatedLatest"),
                "flaggedUnmaintained": bool(doc.get("isUnmaintained")),
                "singleMaintainer": len(maint) == 1,
                "noReleaseIn24Months": days is not None and days > UNMAINTAINED_DAYS}

    def _alternatives(self, q: ParsedQuestion) -> dict:
        out = []
        for name in q.packages:
            pkey = f"npm:{name}"
            doc = self.docs.package(pkey) or {}
            query = " ".join([doc.get("description") or name, " ".join(doc.get("keywords") or [])])
            cands = []
            for hit in self.docs.search_packages(query, top=25):
                cand = hit.document.get("name") or ""
                # Skip the package itself and its own sub-packages (e.g. @esbuild/linux-x64).
                if hit.key == pkey or name.lstrip("@").split("/")[0] in cand:
                    continue
                m = self._maintenance(hit.key)
                cands.append({"package": hit.document.get("name"), "description": hit.document.get("description"),
                              "latestVersion": hit.document.get("latestVersion"), **m})
            # Prefer maintained candidates: released in the last 24 months, not deprecated.
            cands.sort(key=lambda c: (c["noReleaseIn24Months"] or bool(c["deprecated"]) or c["flaggedUnmaintained"],
                                      -(c["maintainerCount"] or 0) if c["maintainerCount"] else 0))
            out.append({"package": name, "description": doc.get("description"),
                        "maintenance": self._maintenance(pkey), "candidates": cands[:6],
                        "note": "Candidates come from semantic search over package descriptions in this "
                                "dataset only; check that the API matches before replacing."})
        return {"alternatives": out}

    def _maintainer(self, q: ParsedQuestion) -> dict:
        snap = q.snapshot or self.default_snapshot
        if q.maintainer:
            pkgs = self.rel.packages_by_maintainer(q.maintainer)
            keys = [f"{p}@{v}" for p in pkgs for v, _ in self.rel.package_versions(p)]
            hits = self.rel.closure_hits(keys, [snap])
            apps = sorted({h.application for h in hits})
            sole = [p for p in pkgs if len(self.rel.package_facts([p])[p].maintainers) == 1]
            return {"maintainer": q.maintainer, "snapshot": snap, "packages": pkgs, "soleMaintainerOf": sole,
                    "applicationsAbove": apps,
                    "packagesInSnapshot": sorted({name_of(h.version_key) for h in hits})}
        # No name: list widely used packages that rest on one maintainer (design report "Maintainer risk").
        rows = []
        for vk, n in self.rel.concentration(snap, top=60):
            pkey = f"npm:{name_of(vk)}"
            m = self._maintenance(pkey)
            if m["singleMaintainer"] or m["noReleaseIn24Months"]:
                rows.append({"versionKey": vk, "applicationCount": n, **m})
        return {"snapshot": snap, "riskyPackages": rows[:12]}

    def _concentration(self, q: ParsedQuestion) -> dict:
        snap = q.snapshot or self.default_snapshot
        rows = []
        for vk, n in self.rel.concentration(snap, top=15):
            m = self._maintenance(f"npm:{name_of(vk)}")
            rows.append({"versionKey": vk, "applicationCount": n, "maintainerCount": m["maintainerCount"],
                         "lastPublished": m["lastPublished"]})
        return {"snapshot": snap, "top": rows}

    def _alerts(self, q: ParsedQuestion) -> dict:
        snap = q.snapshot or self.default_snapshot
        alerts = self.rel.alerts(snap)
        if q.apps:
            alerts = [a for a in alerts if a["application"] in q.apps]
        return {"snapshot": snap, "alerts": alerts}

    def _overview(self, q: ParsedQuestion) -> dict:
        rows = [self.rel.snapshot_summary(s.label) | {"asOfDate": s.as_of_date, "type": s.snapshot_type}
                for s in self.snapshots]
        return {"snapshots": rows, "defaultSnapshot": self.default_snapshot}

    # Used only by the agent tools (no keyword routes here in parse.py).
    def _dependency_paths(self, q: ParsedQuestion) -> dict:
        """How each tool reaches a package: graph paths from the tool's root down to the package."""
        default = q.snapshot or self.default_snapshot
        targets = {app: self._app_snapshot(app, ver, default) for app, ver in q.apps.items()}
        out = []
        for name, ver in q.packages.items():
            pkey = f"npm:{name}"
            keys = [f"{pkey}@{v}" for v, _ in self.rel.package_versions(pkey)
                    if not ver or v == ver or v.startswith(ver + ".")]
            snaps = sorted({t["snapshot"] for t in targets.values()} or {default})
            rows = []
            for h in self.rel.closure_hits(keys, snaps):
                t = targets.get(h.application)
                if targets and (not t or t["snapshot"] != h.snapshot):
                    continue
                rows.append({"application": h.application, "appVersion": h.app_version, "snapshot": h.snapshot,
                             "versionKey": h.version_key, "relation": h.relation,
                             "paths": self._paths(h.application, h.snapshot, h.version_key, 3)})
                if len(rows) >= 20:
                    break
            out.append({"package": name, "askedVersion": ver, "snapshots": snaps, "reached": rows,
                        "confirmCommand": f"npm ls {name}"})
        return {"packages": out, "targets": targets}

    def _catalog(self, q: ParsedQuestion) -> dict:
        """The tracked tools, their covered versions and the snapshots."""
        return {"applications": [{"name": a.name, "category": a.category, "versions": a.versions}
                                 for a in self.apps.values()],
                "snapshots": [vars(s) for s in self.snapshots], "defaultSnapshot": self.default_snapshot}

    def _search(self, q: ParsedQuestion) -> dict:
        snap = q.snapshot or self.default_snapshot
        if not content_words(q.text):
            return {"help": True, "snapshot": snap, "results": [], "targets": {}}
        # Say "not in the data" instead of listing loosely related advisories: the search always
        # returns its best matches, even for a package we do not have or an unrelated question.
        if q.unknown_packages and not (q.apps or q.packages or q.advisory_ids):
            return {"notFound": {"packages": [f"{n}@{v}" for n, v in q.unknown_packages.items()],
                                 "packageCount": len(self.package_names)},
                    "snapshot": snap, "results": [], "targets": {}}
        if not (q.apps or q.packages or q.advisory_ids or q.maintainer) and off_topic(q.text):
            return {"offTopic": True, "snapshot": snap, "results": [], "targets": {}}
        search_text = q.text
        if self.query_translator and re.search(r"[^\x00-\x7f]", q.text):
            # The advisory texts are English; translate the question's keywords first.
            try:
                search_text = self.query_translator(q.text) or q.text
            except Exception:  # translation is best effort
                search_text = q.text
        hits = self.docs.search_advisories(search_text, top=40)
        # Rank advisories that reach one of the tools first: exposed in the chosen
        # snapshot, then exposed in any live snapshot, then the rest; withdrawn last.
        facts = self._facts([h.key for h in hits])
        affected = defaultdict(list)
        for a in self.rel.affected_versions([h.key for h in hits]):
            affected[a.osv_id].append(a.version_key)
        all_keys = sorted({k for v in affected.values() for k in v})
        snaps_by_key = defaultdict(set)
        for h in self.rel.closure_hits(all_keys, list(self.snapshot_by_label)):
            snaps_by_key[h.version_key].add(h.snapshot)

        def tier(osv: str) -> int:
            if facts.get(osv, {}).get("withdrawn"):
                return 3
            snaps = set().union(*(snaps_by_key[k] for k in affected[osv])) if affected[osv] else set()
            return 0 if snap in snaps else (1 if snaps else 2)

        ranked = sorted(range(len(hits)), key=lambda i: (tier(hits[i].key), i))[:8]
        osv_ids = [hits[i].key for i in ranked]
        impact = self._impact(osv_ids, q.apps, snap, detail_limit=8)
        return {"query": search_text, "snapshot": snap,
                "hits": [{"osvId": hits[i].key, "score": round(hits[i].score, 4)} for i in ranked],
                "results": impact["results"], "targets": impact["targets"]}


GREETINGS = {"hello", "hi", "hey", "thanks", "thank", "please", "help", "ok", "okay"}


# Words that mark a question as being about software supply-chain risk. A question with none of
# them and no recognised package, tool or advisory id is off topic.
TOPIC_STEMS = (
    "vulnerab", "advisor", "cve", "ghsa", "cwe", "osv", "exploit", "attack", "inject", "xss", "ssrf",
    "csrf", "rce", "redos", "dos", "denial", "overflow", "pollut", "travers", "bypass", "leak", "disclos",
    "auth", "credential", "secret", "token", "cookie", "header", "cors", "crash", "malicious", "malware",
    "backdoor", "supply", "chain", "depend", "package", "npm", "librar", "module", "maintain", "upgrade",
    "update", "patch", "fix", "version", "release", "severity", "critical", "high", "moderate", "risk",
    "secur", "safe", "expos", "affect", "licen", "deprecat", "regex", "regular expression", "sanitiz",
    "prototype", "serializ", "sandbox", "escape", "crypt", "tls", "ssl", "certificate", "path", "file",
    "command", "shell", "memory", "pars", "tool", "snapshot", "alert", "stale", "transitive", "cvss",
    "weakness", "unsafe", "remote code", "privilege", "session", "request", "server", "javascript",
    "node", "framework", "build", "bundl",
)


def off_topic(text: str) -> bool:
    if re.search(r"[^\x00-\x7f]", text):   # non-English: leave it to the search (and its translator)
        return False
    low = text.lower()
    return not any(s in low for s in TOPIC_STEMS)


def _fix_summary(affected: list[AffectedVersion]) -> list[dict]:
    """Fixed version per affected package, independent of which snapshot is exposed, so
    "which version fixes it" is answered even when no tracked tool installs it right now."""
    groups: dict[tuple[str, str | None], dict] = {}
    for a in affected:
        g = groups.setdefault((name_of(a.version_key), a.fixed_version),
                              {"package": name_of(a.version_key), "fixedVersion": a.fixed_version,
                               "fixPublishedAt": a.fix_published_at, "affectedVersions": []})
        g["affectedVersions"].append(ver_of(a.version_key))
    for g in groups.values():
        g["affectedVersions"] = sorted(set(g["affectedVersions"]), key=_version_sort_key)
    return sorted(groups.values(), key=lambda g: (g["package"], _version_sort_key(g["fixedVersion"] or "")))


def _version_sort_key(v: str):
    return [int(x) if x.isdigit() else 0 for x in re.split(r"[.\-+]", v)[:3]]


def content_words(text: str) -> list[str]:
    """Words that can carry a search: not stopwords, not greetings."""
    return [w for w in re.findall(r"[a-z0-9][a-z0-9_.-]+|[\u4e00-\u9fff]+", text.lower())
            if w not in STOPWORDS and w not in GREETINGS]


def _count(items) -> dict[str, int]:
    out: dict[str, int] = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return out
