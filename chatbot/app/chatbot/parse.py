"""Turn a free-text question into entities and an intent.

Parsing is rule based, so the retrieval steps are deterministic and testable;
the language model only writes the final answer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

ADVISORY_RE = re.compile(
    r"\b(GHSA(?:-[23456789cfghjmpqrvwx]{4}){3}|CVE-\d{4}-\d{4,7}|MAL-\d{4}-\d+|OSV-\d{4}-\d+)\b", re.I)
VERSION = r"v?(\d+(?:\.\d+){0,2}(?:-[0-9A-Za-z.-]+)?)"
SNAPSHOT_RE = re.compile(r"\b(BASE|CUR|6MO|12MO|18MO|24MO|36MO|W\d{4}_\d{2})\b", re.I)

# Extra ways people name the 20 applications.
APP_ALIASES = {
    "next": [r"next\.?js", r"nextjs"],
    "nuxt": [r"nuxt\.?js"],
    "@angular/cli": [r"angular[ -]cli", r"angular"],
    "@nestjs/cli": [r"nest(?:js)?[ -]cli", r"nestjs"],
    "create-react-app": [r"create[ -]react[ -]app", r"\bcra\b"],
    "socket.io": [r"socket\.?io"],
    "webpack-cli": [r"webpack"],
}
# Seed names that are also everyday words: only recognised with a version or an alias.
AMBIGUOUS_APPS = {"next"}

# Words that are npm package names but usually mean something else in a question.
STOPWORDS = set("""
a an and any are as at be by can could do does for from has have how i if in is it its me my
no not of on or our so than that the their them then there these this to up us was we were what
when where which who why will with you your all also new old one two time path paths fix fixed
version versions app apps tool tools package packages advisory advisories risk risky affect affected
affects exposed exposure use used using upgrade dependency dependencies latest current week report
safe test tests build server data file files node npm yes ok once ms debug help list show tell
""".split())

INTENT_WORDS = {
    "alternatives": ["alternative", "substitute", "replace", "replacement", "unmaintained", "abandoned",
                     "maintained"],
    "maintainer": ["maintainer", "maintainers", "one person", "bus factor", "single maintainer"],
    "concentration": ["most depended", "concentration", "most apps", "most shared", "depend on most",
                      "rest on", "most tools", "most tracked tools", "most common dependenc",
                      "most widely used", "most used dependenc"],
    "alerts": ["alert", "alerts", "new this week", "newly exposed"],
    "overview": ["overview", "summary", "how many", "statistics", "stats", "trend", "staleness", "snapshot"],
}


# Looser "which packages are shared by the most tools" phrasings, beyond the fixed words above:
# "top shared dependencies", "most common transitive dependencies".
# "most" must sit next to shared/common/used, so "most severe advisories" does not match.
CONCENTRATION_RE = re.compile(
    r"\b(?:most|top)\b[^.?]{0,25}\b(?:shared|common|popular|widely used|depended)\b"
    r"|\b(?:shared|used|depended on) by (?:the )?most\b")


@dataclass
class ParsedQuestion:
    text: str
    advisory_ids: list[str] = field(default_factory=list)
    apps: dict[str, str | None] = field(default_factory=dict)       # app name -> version or None
    packages: dict[str, str | None] = field(default_factory=dict)   # package name -> version or None
    snapshot: str | None = None
    maintainer: str | None = None
    intent: str = "search"
    # name@version written in the question but not in the package store (e.g. a typo or a
    # package outside the 20 tools' trees): answered with "not in the data", not a fuzzy search.
    unknown_packages: dict[str, str] = field(default_factory=dict)


def _norm_id(raw: str) -> str:
    raw = raw.upper()
    return "GHSA-" + raw[5:].lower() if raw.startswith("GHSA-") else raw


def parse_question(text: str, app_names: list[str], package_names: set[str],
                   maintainer_names: set[str] | None = None) -> ParsedQuestion:
    q = ParsedQuestion(text=text)
    lower = text.lower()

    q.advisory_ids = list(dict.fromkeys(_norm_id(m) for m in ADVISORY_RE.findall(text)))
    snap = SNAPSHOT_RE.search(text)
    if snap:
        q.snapshot = snap.group(1).upper()

    # Applications, with an optional version: "vite 5.4.9", "vite@5.4.9", "vite v5".
    for app in app_names:
        patterns = [re.escape(app)] + APP_ALIASES.get(app, [])
        for pat in patterns:
            m = re.search(rf"(?<![\w@/-])(?:{pat})(?:\s*@\s*|\s+v?|\s*=\s*)?{VERSION}?(?![\w/-])", text, re.I)
            if not m:
                continue
            version = m.group(1) if m.lastindex else None
            is_alias = pat != re.escape(app)
            if app in AMBIGUOUS_APPS and not version and not is_alias and f"{app}@" not in lower:
                continue
            q.apps[app] = version
            break

    # Packages named as name@version, or as a known package name.
    for name, ver in re.findall(r"((?:@[\w.-]+/)?[\w.-]+)@" + VERSION, text):
        if name in package_names and name not in q.apps:
            q.packages[name] = ver
        elif name not in package_names and name.lower() not in {a.lower() for a in q.apps}:
            q.unknown_packages[name] = ver
    for token in re.findall(r"(?:@[\w.-]+/)?[a-z0-9][\w.-]*[a-z0-9]", lower):
        if (token in package_names and token not in STOPWORDS and token not in q.apps
                and token not in q.packages and len(token) >= 2
                and not any(token == a.lower() for a in q.apps)):
            q.packages[token] = None

    if maintainer_names:
        m = re.search(r"maintainer\s+@?([\w.-]+)", text, re.I)
        if m:
            cand = m.group(1).lower()
            if cand in maintainer_names:
                q.maintainer = cand

    q.intent = _intent(q, lower)
    return q


def _intent(q: ParsedQuestion, lower: str) -> str:
    def has(kind: str) -> bool:
        return any(w in lower for w in INTENT_WORDS[kind])

    if q.advisory_ids:
        return "advisory"
    if q.maintainer or (has("maintainer") and not q.packages and not has("alternatives")):
        return "maintainer"
    if has("alternatives") and q.packages:
        return "alternatives"
    if has("alerts"):
        return "alerts"
    if has("concentration") or CONCENTRATION_RE.search(lower):
        return "concentration"
    if q.apps and not q.packages:
        return "app"
    if q.packages:
        return "package"
    if has("overview"):
        return "overview"
    return "search"
