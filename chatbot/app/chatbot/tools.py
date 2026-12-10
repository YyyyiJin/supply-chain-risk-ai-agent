"""The lookups the agent can call, as tools.

Each tool is one existing engine lookup (engine.Engine.run with a fixed intent),
so the agent reads exactly the same data as the fixed pipeline. A tool returns:
  - evidence: the engine's dict (kept for the Sources section and the UI)
  - text:     the structured Markdown answer for that evidence, which is what the
              model reads (compact and already worded, which suits small models)

TOOL_SPECS uses JSON Schema, which Ollama, Azure OpenAI, OpenAI and Anthropic all
accept; llm.py wraps it in each provider's format.
"""
from __future__ import annotations

import re
from dataclasses import replace

from app import semver

from app.chatbot.answer import render_structured
from app.chatbot.engine import Engine
from app.chatbot.parse import ADVISORY_RE, ParsedQuestion, _norm_id, parse_question

_SNAPSHOT = {"type": "string",
             "description": "Snapshot label such as BASE, CUR, 6MO, 12MO, 24MO, 36MO or W2026_44. "
                            "Omit to use the user's selected snapshot or the live weekly one."}
_APPS = {"type": "array", "items": {"type": "string"},
         "description": "Tracked tools to check, as name or name@version, e.g. [\"vite@5.4.9\", \"nuxt\"]."}


def _tool(name: str, description: str, properties: dict, required: list[str] | None = None) -> dict:
    return {"name": name, "description": description,
            "parameters": {"type": "object", "properties": {**properties, "snapshot": _SNAPSHOT},
                           "required": required or []}}


# name -> engine intent. Order = the order the model sees them.
TOOL_INTENTS = {
    "lookup_advisory": "advisory",
    "app_exposure": "app",
    "package_info": "package",
    "dependency_paths": "dependency_paths",
    "search_advisories": "search",
    "find_alternatives": "alternatives",
    "maintainer_risk": "maintainer",
    "dependency_concentration": "concentration",
    "weekly_alerts": "alerts",
    "snapshot_overview": "overview",
    "list_tracked_tools": "catalog",
}

TOOL_SPECS = [
    _tool("lookup_advisory",
          "Look up security advisories by id (GHSA-..., CVE-..., MAL-...): severity, CVSS, which tracked tools "
          "install an affected version, the dependency path, the fixed version and whether the fix can be "
          "reached (upgrade ourselves / wait for upstream).",
          {"advisory_ids": {"type": "array", "items": {"type": "string"}}, "apps": _APPS}, ["advisory_ids"]),
    _tool("app_exposure",
          "All active advisories in one tracked tool's dependency tree, most severe first, with paths and fixes.",
          {"app": {"type": "string", "description": "Tracked tool name, e.g. nuxt"},
           "version": {"type": "string", "description": "Tool version, e.g. 3.13.2 (optional)"}}, ["app"]),
    _tool("package_info",
          "Facts about one npm package: maintainers, last release, which tracked tools use it, and the "
          "advisories on its stored versions.",
          {"package": {"type": "string"}, "version": {"type": "string"}, "apps": _APPS}, ["package"]),
    _tool("dependency_paths",
          "Walk the dependency graph: the paths by which tracked tools reach an npm package.",
          {"package": {"type": "string"}, "version": {"type": "string"}, "apps": _APPS}, ["package"]),
    _tool("search_advisories",
          "Search advisories by meaning and keywords (e.g. 'prototype pollution', 'ReDoS in a URL parser'). "
          "Use when the question has no advisory id. Write the query in English.",
          {"query": {"type": "string"}, "apps": _APPS}, ["query"]),
    _tool("find_alternatives",
          "Maintained substitutes for an npm package (for unmaintained or risky packages).",
          {"package": {"type": "string"}}, ["package"]),
    _tool("maintainer_risk",
          "With a maintainer username: their packages and which tracked tools depend on them. Without one: "
          "widely used packages that rest on a single maintainer or have had no release in 24 months.",
          {"maintainer": {"type": "string", "description": "npm username, e.g. ljharb (optional)"}}),
    _tool("dependency_concentration", "The package versions the most tracked tools depend on.", {}),
    _tool("weekly_alerts", "Open alerts (newly exposed tools) for a snapshot.", {"apps": _APPS}),
    _tool("snapshot_overview", "Exposure statistics for every snapshot (the staleness trend).", {}),
    _tool("list_tracked_tools", "The 20 tracked tools, their covered versions and the snapshots.", {}),
]


def _str(value) -> str | None:
    return str(value).strip().lstrip("v") or None if value not in (None, "") else None


class ToolError(ValueError):
    """A bad argument; the message goes back to the model so it can retry."""


class ToolBox:
    def __init__(self, engine: Engine, my_tools: dict[str, str | None] | None = None,
                 snapshot: str | None = None, max_chars: int = 6000, question: str = ""):
        self.engine = engine
        # What the user asked, read by the rule-based parser. Used to correct tool calls a small model
        # gets wrong (wrong tool for a package, a version the user never wrote); see _correct().
        self.asked = (parse_question(question, list(engine.apps), engine.package_names, engine.maintainers)
                      if question else None)
        self.my_tools = {a: v for a, v in (my_tools or {}).items() if a in engine.apps}
        self.snapshot = snapshot if snapshot in engine.snapshot_by_label else None
        self.max_chars = max_chars

    # ------------------------------------------------------------ argument helpers
    def _app_name(self, raw: str) -> str:
        name = raw.strip()
        if name in self.engine.apps:
            return name
        lowered = {a.lower(): a for a in self.engine.apps}
        if name.lower() in lowered:
            return lowered[name.lower()]
        if "/" in name or name.startswith("@"):
            # "@nuxt/vite-builder" is a package inside nuxt's tree, not the nuxt tool itself.
            raise ToolError(f"'{raw}' is an npm package, not one of the tracked tools; use package_info for it")
        # Aliases such as "nextjs" or "angular": reuse the question parser.
        found = parse_question(name, list(self.engine.apps), set()).apps
        if len(found) == 1:
            return next(iter(found))
        raise ToolError(f"'{raw}' is not one of the tracked tools: {', '.join(sorted(self.engine.apps))}")

    def _apps(self, values, version: str | None = None) -> dict[str, str | None]:
        if isinstance(values, str):
            values = [values]
        out: dict[str, str | None] = {}
        for v in values or []:
            m = re.match(r"^(@?[^@\s]+)(?:\s*@\s*|\s+)?v?([0-9][\w.+-]*)?$", str(v).strip())
            if not m:
                raise ToolError(f"cannot read the tool '{v}'; use name or name@version")
            out[self._app_name(m.group(1))] = m.group(2) or version
        # The user's tools from the UI act as a filter, as in the fixed pipeline.
        return out or dict(self.my_tools)

    def _package(self, raw: str) -> tuple[str, str | None]:
        raw = (raw or "").strip()
        m = re.match(r"^((?:@[\w.-]+/)?[\w.-]+)(?:@(.+))?$", raw)
        if not m:
            raise ToolError(f"cannot read the package name '{raw}'")
        name, ver = m.group(1), m.group(2)
        if name not in self.engine.package_names and name.lower() in self.engine.package_names:
            name = name.lower()
        if name not in self.engine.package_names:
            raise ToolError(f"npm package '{name}' is not in the dataset (only packages in the 20 tools' "
                            "dependency trees are stored)")
        return name, ver

    def _package_version(self, pkg: str, ver: str | None) -> str | None:
        """Drop a version that is not a real stored version of the package, unless the user wrote it
        (then the engine reports it as not found). Catches "latest" and the tool's own version."""
        if not ver:
            return None
        ver = ver.strip().lstrip("v")
        asked = (self.asked.packages.get(pkg) if self.asked else None)
        if asked and ver == asked:
            return ver
        stored = [v for v, _ in self.engine.rel.package_versions(f"npm:{pkg}")]
        if any(v == ver or v.startswith(ver + ".") for v in stored):
            return ver
        return asked or None

    def _check_app_version(self, app: str, ver: str | None) -> None:
        """A version newer than every covered version does not exist in the data: say so instead of
        silently answering for an older version."""
        if not ver:
            return
        pv = semver.parse(ver)
        covered = [semver.parse(v) for v in self.engine.apps[app].versions.values()]
        covered = [c for c in covered if c is not None]
        if pv is not None and covered and pv > max(covered):
            newest = max(self.engine.apps[app].versions.values(), key=lambda v: semver.parse(v) or pv)
            raise ToolError(f"{app}@{ver} is not in the data (newest covered version: {newest}). Tell the user "
                            f"this version was not found; do not answer for another version.")

    def _correct(self, name: str, args: dict) -> tuple[str, dict]:
        """Fix two tool choices small models get wrong, using what the user actually asked."""
        a = self.asked
        if a is None:
            return name, args
        # A package that is not one of the tracked tools ("@nuxt/vite-builder@3.13.2") was asked about,
        # but the model looked up a whole tool's tree.
        if name == "app_exposure" and a.packages and not a.apps:
            pkg, ver = next(iter(a.packages.items()))
            return "package_info", {"package": pkg, **({"version": ver} if ver else {})}
        # "Who maintains simple-git?": the package's maintainers, even if a maintainer has the same name.
        if name == "maintainer_risk":
            m = str(args.get("maintainer") or "").strip().lstrip("@").lower()
            if m and m in a.packages and a.maintainer != m:
                return "package_info", {"package": m}
        return name, args

    def _snapshot(self, raw: str | None) -> str | None:
        if raw:
            label = raw.strip().upper()
            if label not in self.engine.snapshot_by_label:
                raise ToolError(f"unknown snapshot '{raw}'; known: {', '.join(self.engine.snapshot_by_label)}")
            return label
        return self.snapshot

    # ------------------------------------------------------------ dispatch
    def parsed(self, name: str, args: dict) -> ParsedQuestion:
        """Turn a tool call into the ParsedQuestion the engine expects."""
        if name not in TOOL_INTENTS:
            raise ToolError(f"unknown tool '{name}'")
        q = ParsedQuestion(text=f"{name} {args}", intent=TOOL_INTENTS[name], snapshot=self._snapshot(args.get("snapshot")))
        if name == "lookup_advisory":
            ids = args.get("advisory_ids") or []
            ids = [ids] if isinstance(ids, str) else ids
            q.advisory_ids = list(dict.fromkeys(_norm_id(i.strip()) for i in ids if ADVISORY_RE.fullmatch(i.strip())))
            if not q.advisory_ids:
                raise ToolError("advisory_ids must contain ids like GHSA-xxxx-xxxx-xxxx or CVE-2024-12345")
            q.apps = self._apps(args.get("apps"))
        elif name == "app_exposure":
            app, ver = (self._apps([str(args.get("app") or "")]).popitem())
            ver = _str(args.get("version")) or ver or self.my_tools.get(app)
            if self.asked and self.asked.apps.get(app):
                ver = self.asked.apps[app]          # the version the user wrote wins over the model's guess
            self._check_app_version(app, ver)
            q.apps = {app: ver}
        elif name in ("package_info", "dependency_paths"):
            pkg, ver = self._package(str(args.get("package") or ""))
            q.packages = {pkg: self._package_version(pkg, _str(args.get("version")) or ver)}
            q.apps = self._apps(args.get("apps"))
        elif name == "find_alternatives":
            q.packages = {self._package(str(args.get("package") or ""))[0]: None}
        elif name == "search_advisories":
            q.text = str(args.get("query") or "").strip()
            if not q.text:
                raise ToolError("query is empty")
            q.apps = self._apps(args.get("apps"))
        elif name == "maintainer_risk":
            m = str(args.get("maintainer") or "").strip().lstrip("@").lower()
            if m and m not in self.engine.maintainers:
                raise ToolError(f"maintainer '{m}' is not in the dataset")
            q.maintainer = m or None
        elif name == "weekly_alerts":
            q.apps = self._apps(args.get("apps"))
        return q

    def call(self, name: str, args: dict) -> dict:
        """Run one tool. Returns {"ok", "text", "evidence"}; never raises for bad arguments."""
        try:
            name, args = self._correct(name, args if isinstance(args, dict) else {})
            q = self.parsed(name, args)
        except ToolError as exc:
            return {"ok": False, "text": f"ERROR: {exc}", "evidence": None}
        evidence = self.engine.run(q)
        text = render_structured(evidence)
        base = self._baseline_snapshot(name, args, q)
        if base:
            # "Are we affected?": the latest weekly snapshot shows the newest versions, BASE the pinned
            # versions the project actually uses. Return both so the answer can state them separately.
            latest = q.snapshot or self.engine.default_snapshot
            base_evidence = self.engine.run(replace(q, snapshot=base))
            half = self.max_chars // 2
            text = (f"=== Latest weekly snapshot {latest} (newest tool versions) ===\n{text[:half]}\n\n"
                    f"=== Pinned baseline snapshot {base} (the project's pinned tool versions) ===\n"
                    f"{render_structured(base_evidence)[:half]}")
            evidence = {**evidence, "baseline": base_evidence}
        if len(text) > self.max_chars:
            text = text[:self.max_chars] + "\n\n[result truncated]"
        return {"ok": True, "text": text or "(no result)", "evidence": evidence}

    BASELINE = "BASE"

    def _baseline_snapshot(self, name: str, args: dict, q: ParsedQuestion) -> str | None:
        """BASE, when app_exposure / search_advisories run on the default snapshot (no snapshot chosen by
        the user or the model) and no tool version pins the tree; otherwise None."""
        if name not in ("app_exposure", "search_advisories") or args.get("snapshot") or self.snapshot:
            return None
        if any(q.apps.values()) or self.BASELINE not in self.engine.snapshot_by_label:
            return None
        if (q.snapshot or self.engine.default_snapshot) == self.BASELINE:
            return None
        return self.BASELINE
