"""Reworded versions of the golden questions: same SQL facts, different phrasing.

Tests whether the chatbot still understands a question when users word it their own way:
casual English, terse keyword style, and indirect phrasing. Reads eval/golden.jsonl (build it first)
and writes eval/golden_paraphrase.jsonl, which run_eval scores like any golden set:

    python -m eval.build_paraphrase
    python -m eval.run_eval --mode structured --golden eval/golden_paraphrase.jsonl

summary.md then also has a table per phrasing style.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent

# category -> [(style, template)]; slots are filled from the golden question.
TEMPLATES = {
    "advisory": [
        ("casual", "tell me about {osv} - how bad is it and what's the fix?"),
        ("terse", "{osv} severity and fixed version"),
        ("casual", "Is {osv} serious? What version should I upgrade to?"),
        ("indirect", "A scanner flagged {osv}. What does it mean, how severe is it and which version fixes it?"),
    ],
    "app_exposure": [
        ("casual", "Does {app} {ver} have any known security issues?"),
        ("terse", "{app}@{ver} vulnerabilities"),
        ("casual", "is {app} v{ver} safe to use?"),
        ("indirect", "Our team is still on {app} {ver}. Should we be worried about any advisories?"),
    ],
    "affects_me": [
        ("casual", "We're on {app} {ver}. Are we hit by {osv}?"),
        ("terse", "{osv} impact on {app}@{ver}?"),
        ("indirect", "Security asked whether {osv} matters for a project built on {app} {ver}. Does it?"),
    ],
    "package": [
        ("casual", "any known CVEs for {pkg}@{ver}?"),
        ("terse", "is {pkg} {ver} vulnerable?"),
        ("indirect", "We found {pkg}@{ver} in our lockfile. Which advisories apply to it?"),
    ],
    "dependency_path": [
        ("casual", "how does {app} {ver} end up pulling in {pkg}?"),
        ("terse", "{pkg} version in {app} {ver}"),
        ("indirect", "Our lockfile for {app} {ver} lists {pkg}. Which version is it and what pulls it in?"),
    ],
    "maintainer": [
        ("casual", "who are the maintainers of {pkg}?"),
        ("terse", "{pkg} maintainers"),
        ("indirect", "Before we rely on {pkg}, who actually maintains it?"),
    ],
    "concentration": [
        ("casual", "Which dependencies are shared by the most tools?"),
        ("casual", "What are the most common transitive dependencies across the tracked tools?"),
        ("terse", "top shared dependencies"),
        ("indirect", "If one package broke, which ones would hit the most tracked tools?"),
    ],
}

SLOT_PATTERNS = {
    "advisory": r"What is (?P<osv>\S+)\?",
    "app_exposure": r"Is (?P<app>.+) (?P<ver>\S+) affected",
    "affects_me": r"My project uses (?P<app>.+) (?P<ver>\S+)\. Does (?P<osv>\S+) affect me\?",
    "package": r"affect (?P<pkg>.+)@(?P<ver>[^@?]+)\?",
    "dependency_path": r"Which version of (?P<pkg>\S+) does (?P<app>.+) (?P<ver>\S+) use",
    "maintainer": r"Who maintains the npm package (?P<pkg>\S+)\?",
    "concentration": r".*",
}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--golden", default=str(HERE / "golden.jsonl"))
    ap.add_argument("--out", default=str(HERE / "golden_paraphrase.jsonl"))
    ap.add_argument("--per-category", type=int, default=2, help="golden questions reworded per category")
    args = ap.parse_args()

    golden = [json.loads(l) for l in open(args.golden, encoding="utf-8") if l.strip()]
    used = defaultdict(int)
    out = []
    for g in golden:
        cat = g["category"]
        if cat not in TEMPLATES or used[cat] >= args.per_category:
            continue
        m = re.search(SLOT_PATTERNS[cat], g["question"])
        if not m:
            continue
        used[cat] += 1
        for i, (style, tpl) in enumerate(TEMPLATES[cat], 1):
            q = tpl.format(**m.groupdict())
            out.append({**g, "id": f"{g['id']}-p{i}", "question": q, "style": style, "original": g["question"]})
    with open(args.out, "w", encoding="utf-8") as f:
        for it in out:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    by = defaultdict(int)
    for it in out:
        by[it["style"]] += 1
    print(f"{len(out)} reworded questions -> {args.out} ({', '.join(f'{k} {v}' for k, v in by.items())})")


if __name__ == "__main__":
    main()
