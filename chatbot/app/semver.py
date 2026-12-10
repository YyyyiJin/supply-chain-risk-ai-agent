"""Minimal npm-compatible semver: version comparison, npm range matching and
OSV affected-range evaluation.

Only what the system needs is implemented:
  * parse / compare versions with prerelease precedence (semver 2.0.0)
  * npm ranges: ||, hyphen ranges, ^, ~, x-ranges, comparators, "*", ""
  * OSV SEMVER ranges (introduced / fixed / last_affected / limit events)
"""
from __future__ import annotations

import re
from functools import total_ordering

_VERSION_RE = re.compile(
    r"^\s*v?=?\s*(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?\s*$"
)


@total_ordering
class SemVer:
    __slots__ = ("major", "minor", "patch", "pre", "raw")

    def __init__(self, text: str):
        m = _VERSION_RE.match(text)
        if not m:
            raise ValueError(f"not a semver version: {text!r}")
        self.major, self.minor, self.patch = int(m[1]), int(m[2]), int(m[3])
        self.pre = tuple(m[4].split(".")) if m[4] else ()
        self.raw = text.strip()

    def _key(self):
        # A version without prerelease sorts after any prerelease of itself.
        pre_key = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in self.pre)
        return (self.major, self.minor, self.patch, 0 if self.pre else 1, pre_key)

    def __eq__(self, other):
        return self._key() == other._key()

    def __lt__(self, other):
        return self._key() < other._key()

    def __hash__(self):
        return hash(self._key())

    def __repr__(self):
        return f"SemVer({self.raw})"


def parse(text: str) -> SemVer | None:
    try:
        return SemVer(text)
    except (ValueError, TypeError):
        return None


def compare(a: str, b: str) -> int:
    va, vb = SemVer(a), SemVer(b)
    return (va > vb) - (va < vb)


# ---------------------------------------------------------------- npm ranges

_XR = r"(?:x|X|\*|\d+)"
_PARTIAL_RE = re.compile(
    rf"^v?({_XR})(?:\.({_XR})(?:\.({_XR})(?:-([0-9A-Za-z.-]+))?)?)?(?:\+[0-9A-Za-z.-]+)?$"
)


def _is_x(p):
    return p is None or p in ("x", "X", "*")


def _partial(text: str):
    m = _PARTIAL_RE.match(text)
    if not m:
        raise ValueError(f"bad partial version {text!r}")
    return m[1], m[2], m[3], m[4]


def _v(major, minor, patch, pre=None) -> SemVer:
    return SemVer(f"{major}.{minor}.{patch}" + (f"-{pre}" if pre else ""))


def _desugar(token: str) -> list[tuple[str, SemVer]]:
    """Turn one range token (^1.2, ~1, >=1.0.0, 1.x, ...) into comparators."""
    m = re.match(r"^(<=|>=|<|>|=|\^|~>?)?\s*(.*)$", token)
    op, rest = m[1] or "", m[2]
    if rest in ("", "*", "x", "X", "latest"):
        return [(">=", _v(0, 0, 0))] if op not in ("<", ">") else [("<", _v(0, 0, 0))]
    M, mi, p, pre = _partial(rest)
    if op == "^":
        if _is_x(M):
            return [(">=", _v(0, 0, 0))]
        M = int(M)
        if _is_x(mi):
            return [(">=", _v(M, 0, 0)), ("<", _v(M + 1, 0, 0, "0"))]
        mi = int(mi)
        if _is_x(p):
            if M == 0:
                return [(">=", _v(0, mi, 0)), ("<", _v(0, mi + 1, 0, "0"))]
            return [(">=", _v(M, mi, 0)), ("<", _v(M + 1, 0, 0, "0"))]
        p = int(p)
        lo = _v(M, mi, p, pre)
        if M != 0:
            return [(">=", lo), ("<", _v(M + 1, 0, 0, "0"))]
        if mi != 0:
            return [(">=", lo), ("<", _v(0, mi + 1, 0, "0"))]
        return [(">=", lo), ("<", _v(0, 0, p + 1, "0"))]
    if op in ("~", "~>"):
        if _is_x(M):
            return [(">=", _v(0, 0, 0))]
        M = int(M)
        if _is_x(mi):
            return [(">=", _v(M, 0, 0)), ("<", _v(M + 1, 0, 0, "0"))]
        mi = int(mi)
        lo = _v(M, mi, 0 if _is_x(p) else int(p), None if _is_x(p) else pre)
        return [(">=", lo), ("<", _v(M, mi + 1, 0, "0"))]
    # Plain, comparator or x-range.
    if _is_x(M):
        return [(">=", _v(0, 0, 0))] if op in ("", "=", ">=", "<=") else [("<", _v(0, 0, 0))]
    M = int(M)
    if _is_x(mi) or _is_x(p):
        mi_i = 0 if _is_x(mi) else int(mi)
        lo = _v(M, mi_i, 0)
        hi = _v(M + 1, 0, 0, "0") if _is_x(mi) else _v(M, mi_i + 1, 0, "0")
        if op in ("", "="):
            return [(">=", lo), ("<", hi)]
        if op == ">":
            return [(">=", hi)]
        if op == ">=":
            return [(">=", lo)]
        if op == "<":
            return [("<", lo)]
        if op == "<=":
            return [("<", hi)]
    ver = _v(M, int(mi), int(p), pre)
    return [(op or "=", ver)]


def _split_set(text: str) -> list[str]:
    text = re.sub(r"(<=|>=|<|>|=|\^|~>?)\s+", r"\1", text.strip())
    hy = re.match(r"^(\S+)\s+-\s+(\S+)$", text)
    if hy:
        lo, hi = hy[1], hy[2]
        out = [f">={lo}"]
        HM, Hm, Hp, Hpre = _partial(hi)
        if _is_x(Hm):
            out.append(f"<{int(HM) + 1}.0.0-0")
        elif _is_x(Hp):
            out.append(f"<{HM}.{int(Hm) + 1}.0-0")
        else:
            out.append(f"<={hi}")
        return out
    return text.split()


def _test(op: str, ref: SemVer, v: SemVer) -> bool:
    return {
        "=": v == ref, "<": v < ref, "<=": v <= ref, ">": v > ref, ">=": v >= ref,
    }[op]


def satisfies(version: str, range_text: str, include_prerelease: bool = False) -> bool:
    """npm semantics: does `version` satisfy `range_text`? Unknown syntax -> False."""
    v = parse(version)
    if v is None or range_text is None:
        return False
    range_text = range_text.strip()
    # Non-registry specifiers (git urls, tags, file:, npm: aliases) cannot be tested.
    if range_text.startswith("npm:"):
        range_text = range_text.rsplit("@", 1)[-1]
    if re.search(r"[:/#]", range_text):
        return False
    for alt in range_text.split("||"):
        try:
            comps = [c for tok in _split_set(alt) for c in _desugar(tok)]
        except (ValueError, TypeError):
            continue
        if not all(_test(op, ref, v) for op, ref in comps):
            continue
        if v.pre and not include_prerelease:
            # npm only lets a prerelease match a comparator on the same tuple.
            if not any(ref.pre and (ref.major, ref.minor, ref.patch) == (v.major, v.minor, v.patch)
                       for _, ref in comps):
                continue
        return True
    return False


def max_satisfying(versions, range_text: str) -> str | None:
    best = None
    for ver in versions:
        if satisfies(ver, range_text):
            if best is None or SemVer(ver) > SemVer(best):
                best = ver
    return best


# ---------------------------------------------------------------- OSV ranges

def osv_range_affects(version: str, events: list[dict]) -> tuple[bool, str | None]:
    """Evaluate one OSV SEMVER/ECOSYSTEM range for `version`.

    Returns (affected, fixed_version) where fixed_version is the first 'fixed'
    event above the version, when the version is affected.
    """
    v = parse(version)
    if v is None:
        return False, None

    def ev_ver(e):
        val = next(iter(e.values()))
        return _v(0, 0, 0) if val == "0" else (parse(val) or _v(0, 0, 0))

    ordered = sorted(events, key=ev_ver)
    affected = False
    for e in ordered:
        if "introduced" in e:
            intro = ev_ver(e)
            if v >= intro:
                affected = True
        elif "fixed" in e:
            if v >= ev_ver(e):
                affected = False
        elif "last_affected" in e:
            if v > ev_ver(e):
                affected = False
        elif "limit" in e:
            if v >= ev_ver(e):
                affected = False
    if not affected:
        return False, None
    fixes = [ev_ver(e) for e in ordered if "fixed" in e and ev_ver(e) > v]
    return True, (min(fixes).raw if fixes else None)
