"""Step 4: turn the evidence into an answer.

`render_structured` always runs and produces a Markdown answer from the
evidence alone (the design's "no model reachable" fallback). When a language
model is configured it rewrites that answer in plain language, using only the
evidence. The Sources section is always appended by code, never by the model,
so every answer names the OSV records and snapshots it came from.
"""
from __future__ import annotations

import json
import logging

from app.chatbot.llm import LLM, LLMError

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the Supply-Chain Risk Intelligence assistant. You explain what npm \
security advisories mean for users of 20 popular npm tools (vite, nuxt, next, express, jest, ...).

Rules:
- Use ONLY the facts in the EVIDENCE JSON and the DRAFT answer. Never invent versions, paths, \
dates, scores or advisory ids. If the evidence does not cover something, say so.
- Lead with the direct answer (yes/no/how many), then: which tools and versions are exposed, the \
dependency path, whether the fix can be reached (upgrade ourselves / wait for upstream / replace / \
accept and monitor) and why, and what to do next.
- Results describe the typical dependency tree of each tool version in a snapshot, not the user's \
project. Always tell the user to confirm with their own lockfile using the confirm command given \
(for example `npm ls esbuild`).
- Mention advisory ids exactly as given. Do not add a sources section; it is appended automatically.
- Always answer in English. Use concise Markdown (short paragraphs, \
bullets, tables only when they help)."""


# ====================================================================== helpers

def _sev(s: str | None) -> str:
    return {"CRITICAL": "🟥 CRITICAL", "HIGH": "🟧 HIGH", "MODERATE": "🟨 MODERATE",
            "LOW": "🟩 LOW"}.get(s or "", "⬜ UNKNOWN")


def _d(ts: str | None) -> str:
    return ts[:10] if ts else "n/a"


def _adv_header(a: dict) -> str:
    bits = [f"**{a['osvId']}** {_sev(a.get('severity'))}"]
    if a.get("cvssScore") is not None:
        bits.append(f"CVSS {a['cvssScore']}")
    bits.append(f"published {_d(a.get('published'))}")
    line = " · ".join(bits)
    if a.get("summary"):
        line += f"\n\n> {a['summary']}"
    if a.get("withdrawn"):
        line += f"\n\n⚠️ This advisory was **withdrawn** on {_d(a['withdrawn'])}; it no longer counts as exposure."
    return line


def _fix_lines(fixes: list[dict], limit: int = 4) -> list[str]:
    out = []
    for f in fixes[:limit]:
        vers = f["affectedVersions"]
        shown = ", ".join(vers[:6]) + (f" and {len(vers) - 6} more" if len(vers) > 6 else "")
        if f["fixedVersion"]:
            out.append(f"- **Fix:** `{f['package']}` fixed in **{f['fixedVersion']}**"
                       + (f" (released {_d(f['fixPublishedAt'])})" if f.get("fixPublishedAt") else "")
                       + f"; affected versions in our data: {shown}")
        else:
            out.append(f"- **Fix:** no fixed version of `{f['package']}` is published yet; "
                       f"affected versions in our data: {shown}")
    if len(fixes) > limit:
        out.append(f"- ({len(fixes) - limit} more affected packages)")
    return out


def _impact_block(r: dict, show_snapshots: bool = True) -> list[str]:
    out = [_adv_header(r["advisory"]), ""]
    apps = r["exposedApplications"]
    if apps:
        out.append(f"**Exposed ({len(apps)}):** " + ", ".join(
            f"`{e['application']}@{e['appVersion']}` ({e['snapshot']})" for e in apps))
        out.append("")
        for e in apps:
            for av in e["affectedVersions"]:
                out.append(f"- **{e['application']}@{e['appVersion']}** installs `{av['versionKey'][4:]}` "
                           f"({av['relation'].lower()})")
                for p in av["paths"][:2]:
                    out.append(f"  - Path: `{p['text']}`")
                if av["fixedVersion"]:
                    out.append(f"  - Fixed in **{av['fixedVersion']}**"
                               + (f" (released {_d(av['fixPublishedAt'])})" if av.get("fixPublishedAt") else ""))
                if av.get("fix"):
                    out.append(f"  - **{av['fix']['decision']}**: {av['fix']['explanation']}")
                out.append(f"  - Confirm on your side: `{av['confirmCommand']}`")
            if e.get("minimumSafeUpgrade"):
                out.append(f"  - Upgrade target: {e['minimumSafeUpgrade']['note']}")
        shown = {f"{e['application']}@{e['appVersion']}" for e in apps}
        for lbl in sorted({e["snapshot"] for e in apps}):
            others = [a for a in r.get("exposureBySnapshot", {}).get(lbl, []) if a not in shown]
            if others:
                out.append(f"- Also exposed in {lbl}: {', '.join(others)}")
    else:
        out.append("No tool in the selected snapshot installs an affected version.")
    for ne in r.get("notExposed", []):
        out.append(f"- `{ne['application']}@{ne['appVersion']}` ({ne['snapshot']}): not exposed.")
    if r.get("fixes"):
        # After the exposure verdict, so the answer still opens with "affected or not".
        out += [""] + _fix_lines(r["fixes"])
    if show_snapshots and r.get("exposureBySnapshot"):
        out.append("")
        out.append("<details><summary>Exposure in every snapshot</summary>\n")
        out.append("| Snapshot | Exposed tools |\n|---|---|")
        for lbl, apps_ in r["exposureBySnapshot"].items():
            out.append(f"| {lbl} | {', '.join(apps_)} |")
        out.append("\n</details>")
    out.append("")
    return out


def _target_note(targets: dict) -> list[str]:
    out = []
    for app, t in (targets or {}).items():
        if t.get("exact") is False:
            out.append(f"ℹ️ {app}@{t.get('asked')} is not one of the covered versions; using the closest "
                       f"covered version {app}@{t.get('version')} (snapshot {t['snapshot']}) as the typical tree.")
    return out


# ------------------------------------------------- verdict first, action last
# The rule-based answer used to open with the advisory card and leave the reader to work out
# "am I affected and what do I do". These two helpers state that explicitly, from the same
# evidence, so the answer reads like the agent's without a model call.

def _pkg_of(vk: str) -> str:
    """'npm:esbuild@0.21.5' -> 'esbuild' (also handles scoped names)."""
    name = vk.removeprefix("npm:")
    return name.rsplit("@", 1)[0] if name.rfind("@") > 0 else name


def _verdict_line(r: dict, targets: dict | None) -> str:
    adv = r["advisory"]
    osv = adv["osvId"]
    if adv.get("withdrawn"):
        return f"**No, {osv} does not affect you any more:** it was withdrawn on {_d(adv['withdrawn'])}."
    apps = r["exposedApplications"]
    if targets:
        parts = []
        for e in apps:
            vers = ", ".join(f"`{av['versionKey'][4:]}` ({av['relation'].lower()})" for av in e["affectedVersions"])
            parts.append(f"**Yes, {osv} affects {e['application']}@{e['appVersion']}**: "
                         f"its dependency tree installs {vers}, which is in the affected range.")
        for ne in r.get("notExposed", []):
            parts.append(f"**No, {osv} does not affect {ne['application']}@{ne['appVersion']}**: "
                         f"no affected version is in its dependency tree (snapshot {ne['snapshot']}).")
        return "\n\n".join(parts)
    if apps:
        names = ", ".join(f"{e['application']}@{e['appVersion']}" for e in apps)
        return f"**{osv} is exposed in {len(apps)} of the tracked tools** ({apps[0]['snapshot']}): {names}."
    return ""


def _major(v: str | None) -> str | None:
    return v.lstrip("v").split(".")[0] if v else None


def _upgrade_risk(current: str | None, target: str) -> str:
    cur, new = _major(current), _major(target)
    if cur and new and cur != new:
        return f"⚠️ Risk: major version change ({cur}.x → {new}.x); read the release notes and test before shipping."
    return "Risk: low, same major version; still run your tests."


def _action_items(r: dict) -> list[str]:
    """What to do, from the fix verdicts already in the evidence: confirm first, then the fix options
    (each with its risk), then the fallback of waiting."""
    confirm: list[str] = []
    direct: list[str] = []        # fixes that need no trade-off
    upgrades: list[str] = []      # option 1: move the tool to a version without the advisory
    overrides: list[str] = []     # option 2: force the fixed package version
    waits: list[str] = []
    for e in r["exposedApplications"]:
        app = f"{e['application']}@{e['appVersion']}"
        blocked = False
        for av in e["affectedVersions"]:
            pkg, fixed, fx = _pkg_of(av["versionKey"]), av.get("fixedVersion"), av.get("fix") or {}
            v = fx.get("verdict")
            if v == "UPGRADE_APP":
                direct.append(f"Upgrade `{e['application']}` to **{fixed}** or later. "
                              + _upgrade_risk(e["appVersion"], fixed))
            elif v == "REFRESH_LOCKFILE":
                direct.append(f"Run `npm update {pkg}` (or refresh the lockfile) to get `{pkg}@{fixed}`; "
                              f"`{fx.get('blockingParent') or e['application']}` already allows it. Risk: low.")
            elif v in ("WAIT_FOR_APP", "WAIT_FOR_PARENT"):
                blocked = True
                parent = fx.get("blockingParent") or app
                who = e["application"] if v == "WAIT_FOR_APP" else _pkg_of("npm:" + parent)
                overrides.append(f"Force `{pkg}@{fixed}` with an npm `overrides` entry. ⚠️ Risk: `{parent}` only "
                                 f"accepts `{pkg}@\"{fx.get('requirement')}\"`, so this combination was never "
                                 f"released or tested by `{who}`; run your build and tests.")
                waits.append(f"Otherwise wait for a `{who}` release that allows `{pkg} >= {fixed}`. Upgrading "
                             f"`{pkg}` on its own does not work because `{parent}` only accepts "
                             f"`{pkg}@\"{fx.get('requirement')}\"`.")
            elif v == "NO_FIX":
                waits.append(f"No fixed `{pkg}` is published yet: replace it, or accept the risk and monitor "
                             f"for a fix.")
            if av.get("confirmCommand"):
                confirm.append(f"`{av['confirmCommand']}`")
        m = e.get("minimumSafeUpgrade")
        if m and (blocked or not direct):
            upgrades.append(f"Upgrade to **{m['application']}@{m['version']}**, the lowest version in our data "
                            f"whose tree no longer contains an affected version. "
                            + _upgrade_risk(e["appVersion"], m["version"]))
    items: list[str] = []
    if confirm:
        items.append("Confirm the version your project really installs: " + ", ".join(dict.fromkeys(confirm))
                     + " (our data is the typical tree of each tool version, not your lockfile).")
    items += direct
    options = list(dict.fromkeys(upgrades)) + list(dict.fromkeys(overrides))
    if len(options) > 1:
        items += [f"**Option {i}:** {t}" for i, t in enumerate(options, 1)]
    else:
        items += options
    items += waits
    return list(dict.fromkeys(items))


def _short_fix(av: dict, app: str) -> str | None:
    pkg, fixed, fx = _pkg_of(av["versionKey"]), av.get("fixedVersion"), av.get("fix") or {}
    v = fx.get("verdict")
    if v == "UPGRADE_APP":
        return f"upgrade `{app}` to {fixed} or later"
    if v == "REFRESH_LOCKFILE":
        return f"run `npm update {pkg}` to get {pkg}@{fixed} (already allowed)"
    if v in ("WAIT_FOR_APP", "WAIT_FOR_PARENT"):
        parent = fx.get("blockingParent") or app
        return (f"wait for `{_pkg_of('npm:' + parent)}` to allow `{pkg} >= {fixed}` (`{parent}` accepts only "
                f"`\"{fx.get('requirement')}\"`); an npm `overrides` entry is the stop-gap (⚠️ untested combination)")
    if v == "NO_FIX":
        return f"no fixed `{pkg}` yet: replace it or monitor"
    return None


def _app_action_items(results: list[dict]) -> list[str]:
    """Compact Action list for one tool version: one line per advisory, then the upgrade targets."""
    confirm, lines, targets = [], [], {}
    for r in results:
        osv = r["advisory"]["osvId"]
        for e in r["exposedApplications"]:
            for av in e["affectedVersions"]:
                confirm.append(f"`{av['confirmCommand']}`")
                phrase = _short_fix(av, e["application"])
                if phrase:
                    lines.append(f"{osv} (`{av['versionKey'][4:]}`): {phrase}.")
            m = e.get("minimumSafeUpgrade")
            if m:
                targets.setdefault(f"{m['application']}@{m['version']}", []).append(osv)
    items = []
    if confirm:
        items.append("Confirm what your project really installs: " + ", ".join(dict.fromkeys(confirm)) + ".")
    items += list(dict.fromkeys(lines))
    if targets:
        items.append("Lowest versions in our data without each advisory: " + "; ".join(
            f"**{v}** ({', '.join(o)})" for v, o in targets.items()) + ".")
    return items


def _action_block(items: list[str]) -> list[str]:
    if not items:
        return []
    return ["**✅ Action**", ""] + [f"{i}. {t}" for i, t in enumerate(items, 1)] + [""]


# ====================================================================== renderers

def _r_advisory(ev: dict) -> list[str]:
    out = _target_note(ev.get("targets"))
    if ev.get("unknownAdvisories"):
        out.append("Not found in the advisory store: " + ", ".join(ev["unknownAdvisories"])
                   + ". It may not affect any package in the 20 tools' dependency trees.")
    if not ev["results"]:
        return out or ["No matching advisory was found."]
    for r in ev["results"]:
        verdict = _verdict_line(r, ev.get("targets"))
        if verdict:
            out += [verdict, ""]
    out.append(f"Snapshot: **{', '.join(ev['snapshots'])}**\n")
    for r in ev["results"]:
        out += _impact_block(r)
        out += _action_block(_action_items(r))
    return out


def _r_app(ev: dict) -> list[str]:
    out = []
    for a in ev["applications"]:
        t = a["target"]
        out += _target_note({a["application"]: t})
        sev = ", ".join(f"{k} {v}" for k, v in sorted(a["bySeverity"].items(),
                                                       key=lambda kv: -["UNKNOWN", "LOW", "MODERATE", "HIGH",
                                                                        "CRITICAL"].index(kv[0])))
        out.append(f"### {a['application']}@{t.get('version')} (snapshot {t['snapshot']})")
        if not a["advisoryCount"]:
            out.append(f"**No, {a['application']}@{t.get('version')} is not affected:** no active advisory "
                       "affects any version in this tool's dependency tree.")
        else:
            out.append(f"**Yes, {a['application']}@{t.get('version')} is affected by {a['advisoryCount']} active "
                       f"advisories** in its dependency tree ({sev}).\n")
            out.append("| Advisory | Severity | Affected version(s) | Summary |\n|---|---|---|---|")
            for adv in a["advisories"][:20]:
                out.append(f"| {adv['osvId']} | {adv['severity']} | {', '.join(v[4:] for v in adv['versions'])} "
                           f"| {(adv['summary'] or '')[:90]} |")
            out.append("\n**Most severe, with paths and fixes:**\n")
            for r in a["detailed"][:4]:
                out += _impact_block(r, show_snapshots=False)
            out += _action_block(_app_action_items(a["detailed"][:4]))
        out.append("Covered versions: " + ", ".join(f"{v} ({s})" for s, v in a["coveredVersions"].items()))
        out.append("")
    return out


def _r_package(ev: dict) -> list[str]:
    out = []
    for p in ev["packages"]:
        m = p["maintenance"]
        out.append(f"### {p['package']}" + (f"@{p['askedVersion']}" if p["askedVersion"] else ""))
        if p["facts"] and p["facts"].get("description"):
            out.append(p["facts"]["description"])
        out.append(f"- Maintainers: {m['maintainerCount']} ({', '.join(m['maintainers'][:6])})"
                   f"{' ⚠️ single maintainer' if m['singleMaintainer'] else ''}")
        out.append(f"- Last release: {_d(m['lastPublished'])}"
                   f"{' ⚠️ no release in 24 months' if m['noReleaseIn24Months'] else ''}")
        if m.get("deprecated"):
            out.append(f"- ⚠️ Latest version is deprecated: {m['deprecated']}")
        if m.get("flaggedUnmaintained"):
            out.append("- ⚠️ Flagged as unmaintained in the package record")
        users = sorted({f"{u['application']}@{u['app_version']}" for u in p["usedBy"]})
        out.append(f"- Used by ({p['snapshot']}): " + (", ".join(users) if users else "none of the 20 tools"))
        for path in p["paths"][:5]:
            out.append(f"  - `{path['text']}`")
        if p["advisories"]:
            out.append(f"- Advisories on stored versions: " + ", ".join(
                f"{a['osvId']} ({a['severity']})" for a in p["advisories"][:10]))
            out.append("")
            for r in p["impact"][:3]:
                if r["exposedApplications"]:
                    out += _impact_block(r, show_snapshots=False)
        else:
            out.append("- No active advisory affects the stored versions.")
        out.append("")
    return out


def _r_alternatives(ev: dict) -> list[str]:
    out = []
    for a in ev["alternatives"]:
        m = a["maintenance"]
        out.append(f"### Substitutes for {a['package']}")
        out.append(f"{a['package']}: {m['maintainerCount']} maintainer(s), last release {_d(m['lastPublished'])}"
                   + (", deprecated" if m.get("deprecated") else ""))
        out.append("\n| Candidate | Last release | Maintainers | Description |\n|---|---|---|---|")
        for c in a["candidates"]:
            flag = " ⚠️" if c["noReleaseIn24Months"] or c["deprecated"] or c.get("flaggedUnmaintained") else ""
            out.append(f"| {c['package']}{flag} | {_d(c['lastPublished'])} | {c['maintainerCount']} "
                       f"| {(c['description'] or '')[:80]} |")
        out.append(f"\n{a['note']}\n")
    return out


def _r_maintainer(ev: dict) -> list[str]:
    if "maintainer" in ev:
        return [f"### Maintainer `{ev['maintainer']}` (snapshot {ev['snapshot']})",
                f"- Maintains {len(ev['packages'])} packages in the dataset; sole maintainer of "
                f"{len(ev['soleMaintainerOf'])}: {', '.join(p[4:] for p in ev['soleMaintainerOf'][:15]) or 'none'}",
                f"- Packages in this snapshot's trees: {', '.join(ev['packagesInSnapshot'][:20]) or 'none'}",
                f"- Tools that would be affected if this person disappeared: "
                f"**{', '.join(ev['applicationsAbove']) or 'none'}**"]
    out = [f"### Widely used packages with maintainer risk (snapshot {ev['snapshot']})",
           "| Package version | Tools above it | Maintainers | Last release | Risk |\n|---|---|---|---|---|"]
    for r in ev["riskyPackages"]:
        risk = ", ".join(x for x, f in [("single maintainer", r["singleMaintainer"]),
                                         ("no release in 24 months", r["noReleaseIn24Months"])] if f)
        out.append(f"| {r['versionKey'][4:]} | {r['applicationCount']} | {r['maintainerCount']} "
                   f"| {_d(r['lastPublished'])} | {risk} |")
    return out


def _r_concentration(ev: dict) -> list[str]:
    out = [f"### Packages the most tools rest on (snapshot {ev['snapshot']})",
           "| Package version | Tools above it | Maintainers | Last release |\n|---|---|---|---|"]
    for r in ev["top"]:
        out.append(f"| {r['versionKey'][4:]} | {r['applicationCount']} | {r['maintainerCount']} "
                   f"| {_d(r['lastPublished'])} |")
    return out


def _r_alerts(ev: dict) -> list[str]:
    if not ev["alerts"]:
        return [f"No open alerts for snapshot {ev['snapshot']}."]
    out = [f"### {len(ev['alerts'])} alerts in {ev['snapshot']}",
           "| Status | Tool | Advisory | Severity | Path |\n|---|---|---|---|---|"]
    for a in ev["alerts"]:
        out.append(f"| {a['status']} | {a['application']} | {a['osvId']} | {a['severity']} "
                   f"| `{a['dependencyPath'] or a['versionKey'][4:]}` |")
    return out


def _r_overview(ev: dict) -> list[str]:
    out = ["### Exposure by snapshot",
           "| Snapshot | As of | Versions | Exposed tools | Vulnerable versions | Advisories | By severity |",
           "|---|---|---|---|---|---|---|"]
    for r in ev["snapshots"]:
        sev = ", ".join(f"{k[0]}{v}" for k, v in r["bySeverity"].items())
        out.append(f"| {r['snapshot']} | {r['asOfDate']} | {r['versions']} | {r['exposedApplications']}/"
                   f"{r['applications']} | {r['vulnerableVersions']} | {r['advisories']} | {sev} |")
    out.append("\nOlder trees carry more vulnerable versions: the staleness curve.")
    return out


HELP = """I answer questions about npm security advisories for the 20 tracked tools. Try:

- *My project uses vite 5.4.9. Does GHSA-67mh-4wv8-2f99 affect me?*
- *Which advisories affect nuxt 3.13.2?*
- *Any advisories about prototype pollution in our dependencies?*
- *Which packages do most apps rest on?*
- *Show this week's alerts*"""


def _r_search(ev: dict) -> list[str]:
    if ev.get("help"):
        return [HELP]
    if ev.get("notFound"):
        nf = ev["notFound"]
        return [f"Not found: {', '.join(f'`{p}`' for p in nf['packages'])} is not in our data "
                f"({nf['packageCount']} npm packages from the dependency trees of the tracked tools), "
                "so there is no advisory record for it here. Check the name, or look it up on "
                "https://osv.dev."]
    if ev.get("offTopic"):
        return ["That question is outside what this assistant covers, so there is no data on it here. "
                "Ask about npm advisories for the tracked tools instead, for example *Which advisories "
                "affect nuxt 3.13.2?* or *Who maintains the package tar?*"]
    if not ev["results"]:
        return ["No advisory in the dataset matches that description."]
    out = _target_note(ev.get("targets"))
    out.append(f"Advisories that match by meaning and keywords (snapshot {ev['snapshot']}):\n")
    for r in ev["results"]:
        a = r["advisory"]
        apps = r["exposedApplications"]
        exposed = ", ".join(f"{e['application']}@{e['appVersion']}" for e in apps) or "none of the tools"
        elsewhere = [lbl for lbl in r.get("exposureBySnapshot", {}) if lbl != ev["snapshot"]]
        line = (f"- **{a['osvId']}** {_sev(a.get('severity'))} · {', '.join(a.get('packages', [])[:4])} — "
                f"{a.get('summary') or ''}\n  - Exposed in {ev['snapshot']}: {exposed}")
        if elsewhere:
            line += f"; also in {', '.join(elsewhere)}"
        if a.get("withdrawn"):
            line += " (withdrawn)"
        out.append(line)
    out.append("\nAsk about one of these ids for paths and fixes.")
    return out


def _r_dependency_paths(ev: dict) -> list[str]:
    out = _target_note(ev.get("targets"))
    for p in ev["packages"]:
        name = p["package"] + (f"@{p['askedVersion']}" if p["askedVersion"] else "")
        out.append(f"### How the tools reach {name} (snapshot {', '.join(p['snapshots'])})")
        if not p["reached"]:
            out.append("No selected tool installs this package in that snapshot.")
        for r in p["reached"]:
            out.append(f"- **{r['application']}@{r['appVersion']}** installs `{r['versionKey'][4:]}` "
                       f"({r['relation'].lower()})")
            for path in r["paths"]:
                out.append(f"  - Path: `{path['text']}`")
        out.append(f"\nConfirm on your side: `{p['confirmCommand']}`\n")
    return out


def _r_catalog(ev: dict) -> list[str]:
    out = ["### Tracked tools and covered versions", "| Tool | Category | Covered versions |\n|---|---|---|"]
    for a in ev["applications"]:
        out.append(f"| {a['name']} | {a['category']} | "
                   + ", ".join(f"{v} ({s})" for s, v in a["versions"].items()) + " |")
    out.append("\nSnapshots: " + ", ".join(f"{s['label']} ({s['as_of_date']})" for s in ev["snapshots"])
               + f". Default: {ev['defaultSnapshot']}.")
    return out


RENDERERS = {"advisory": _r_advisory, "app": _r_app, "package": _r_package, "alternatives": _r_alternatives,
             "maintainer": _r_maintainer, "concentration": _r_concentration, "alerts": _r_alerts,
             "overview": _r_overview, "search": _r_search, "dependency_paths": _r_dependency_paths,
             "catalog": _r_catalog}


def render_structured(ev: dict) -> str:
    return "\n".join(RENDERERS[ev["intent"]](ev)).strip()


# ====================================================================== sources

def collect_sources(ev: dict, snapshot_dates: dict[str, str]) -> list[dict]:
    osv, snaps = [], set()

    def walk(node):
        if isinstance(node, dict):
            if "osvId" in node and isinstance(node["osvId"], str):
                osv.append(node["osvId"])
            for k in ("snapshot",):
                if isinstance(node.get(k), str):
                    snaps.add(node[k])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(ev)
    seen, out = set(), []
    for o in osv:
        if o not in seen:
            seen.add(o)
            out.append({"type": "OSV record", "id": o, "url": f"https://osv.dev/vulnerability/{o}"})
    for s in sorted(snaps):
        if s in snapshot_dates:
            out.append({"type": "Dependency tree", "id": f"snapshot {s}",
                        "detail": f"npm resolution as of {snapshot_dates[s]}"})
    return out[:25]


def sources_markdown(sources: list[dict]) -> str:
    if not sources:
        return ""
    parts = []
    for s in sources:
        parts.append(f"[{s['id']}]({s['url']})" if s.get("url") else f"{s['id']} ({s.get('detail', '')})")
    return "\n\n---\n**Sources:** " + " · ".join(parts)


# ====================================================================== compose

def _trim(ev: dict, limit: int = 14000) -> str:
    text = json.dumps(ev, ensure_ascii=False, default=str)
    if len(text) <= limit:
        return text
    slim = json.loads(text)
    for r in slim.get("results", []):
        r.pop("exposureBySnapshot", None)
        if r.get("advisory"):
            r["advisory"].pop("details", None)
    text = json.dumps(slim, ensure_ascii=False)
    return text[:limit]


def compose_answer(ev: dict, llm: LLM | None, history: list[dict] | None,
                   snapshot_dates: dict[str, str]) -> dict:
    draft = render_structured(ev)
    sources = [] if ev.get("help") else collect_sources(ev, snapshot_dates)
    mode, text, error = "structured", draft, None
    if llm is not None and llm.enabled:
        # Model call #1: rewrite the structured draft in plain language.
        # MOVING TO AZURE: nothing to change here; LLM_PROVIDER=azure_openai routes this
        # call to Azure OpenAI. Larger Azure models handle longer evidence, so you may
        # raise the _trim() limit (characters of evidence JSON sent to the model).
        user = (f"QUESTION:\n{ev['question']}\n\nEVIDENCE (JSON):\n{_trim(ev)}\n\n"
                f"DRAFT (structured answer built from the evidence):\n{draft}\n\n"
                "Write the final answer for the user.")
        msgs = [m for m in (history or [])[-6:] if m.get("role") in ("user", "assistant")]
        msgs.append({"role": "user", "content": user})
        try:
            text = llm.chat(SYSTEM_PROMPT, msgs)
            mode = f"llm:{llm.label}"
        except LLMError as exc:
            log.warning("LLM unavailable, returning structured answer: %s", exc)
            error = str(exc)
    return {"answer": text + sources_markdown(sources), "mode": mode, "sources": sources,
            "llmError": error, "draft": draft if mode != "structured" else None}
