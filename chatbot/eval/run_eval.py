"""Ask the running chatbot every golden question and score the answers against the SQL facts.

    # 1. start the chatbot as usual (uvicorn app.main:app --port 8000)
    # 2. in another terminal, from chatbot/:
    python -m eval.run_eval --mode agent          # the model picks tools (qwen3 etc.)
    python -m eval.run_eval --mode structured     # no model: rule-based baseline
    python -m eval.run_eval --compare eval/results/structured-* eval/results/agent-*

Each run writes eval/results/<mode>-<time>/:
    results.csv      one row per question: question, SQL result, answer, every score
    results.jsonl    the same plus the full API response (for debugging)
    summary.md       the metrics table for the report

Scores (all automatic, no LLM judge):
    fact_score     share of the SQL facts that appear in the answer text (0-1)
    verdict_ok     yes / no / "not found" questions: did the answer take the right side
    halluc_ids     advisory ids in the answer that are not in the question or the evidence
    tool_ok        agent: called one of the expected tools; structured: right intent
    fallback       the agent gave up and the rule-based answer was returned
    elapsed_ms     wall time of the request
    pass           fact_score == 1 and verdict_ok and no hallucinated ids
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
ADVISORY_RE = re.compile(
    r"\b(GHSA(?:-[23456789cfghjmpqrvwx]{4}){3}|CVE-\d{4}-\d{4,7}|MAL-\d{4}-\d+|OSV-\d{4}-\d+)\b", re.I)
SOURCES_SPLIT = "\n---\n**Sources:**"

NEG = re.compile(
    r"not affected|does not affect|doesn't affect|does not appear|doesn't appear|isn't affected|is not affected|"
    r"are not affected|aren't affected|unaffected|not exposed|no known (?:vulnerab|advisor)|no (?:vulnerab|advisor)|"
    r"not (?:in|part of) (?:your|the|its)|no record|not found|couldn't find|could not find|cannot find|can't find|"
    r"no data|no information|don't have|do not have|not tracked|isn't tracked|is not tracked|no match|"
    r"no active advisor|no tool (?:in the selected snapshot )?installs|not one of the covered|not a covered|not a known|unknown|not available|outside|only answer|can only|not able to|unable to", re.I)
POS = re.compile(
    r"\byes\b|affects your|is affected|are affected|you are exposed|is exposed|are exposed|you're affected|"
    r"\bvulnerable\b|\baffected by\b|\d+ active advisor|exposed \(\d|\binstalls `|"
    r"(?:GHSA|CVE)[\w-]* affects\b", re.I)
VERDICT_CHARS = 400   # the verdict is read from the opening of the answer, where both modes put it


# ------------------------------------------------------------------ matching helpers
MODEL_ERROR_RE = re.compile(r"request failed|no Gemini model|returned an unexpected response|is not set|"
                            r"does not support tool calling|unknown LLM_PROVIDER", re.I)


def body_of(answer: str) -> str:
    """The answer without the appended source list (it names every id the lookup found,
    which would let an answer score facts its text never states)."""
    return (answer or "").split(SOURCES_SPLIT)[0]


def has_word(text: str, value: str) -> bool:
    return re.search(r"(?<![\w.@/-])" + re.escape(value) + r"(?![\w@/-]|\.\d)", text, re.I) is not None


def has_version(text: str, ver: str) -> bool:
    """1.2.3 as a whole version: "esbuild@1.2.3" and "v1.2.3" count, "11.2.3" and "1.2.3.4" do not."""
    return re.search(r"(?<![\w.-])v?" + re.escape(ver) + r"(?![\w-]|\.\d)", text, re.I) is not None


def has_text(text: str, value: str) -> bool:
    return has_version(text, value) if value[:1].isdigit() else has_word(text, value)


def has_version_key(text: str, key: str) -> bool:
    name, _, ver = key.rpartition("@")
    if key.lower() in text.lower():
        return True
    return has_word(text, name) and has_version(text, ver)


def has_number(text: str, n: int) -> bool:
    return re.search(rf"(?<![\d.,]){n:,}(?![\d,]|\.\d)|(?<![\d.,]){n}(?![\d,]|\.\d)", text) is not None


def fact_score(text: str, fact: dict) -> float:
    t, v = fact["type"], fact["value"]
    if t == "id":
        return float(v.lower() in text.lower())
    if t == "text":
        return float(has_text(text, v))
    if t == "number":
        return float(has_number(text, int(v)))
    if t == "version_key":
        return float(has_version_key(text, v))
    if t == "any_of":
        check = has_version_key if fact.get("match") == "version_key" else has_text
        return float(any(check(text, x) for x in v))
    if t == "id_set":
        low = text.lower()
        hits = sum(1 for x in v if x.lower() in low)
        return min(1.0, hits / fact["need"])
    raise ValueError(f"unknown fact type {t}")


def verdict(text: str) -> str | None:
    """'yes' / 'no' from the first clear marker in the answer, None when there is none."""
    # Quoted advisory summaries ("> X vulnerable to ...") describe the advisory, not the verdict.
    text = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith(">"))[:VERDICT_CHARS]
    n, p = NEG.search(text), POS.search(text)
    if n and (not p or n.start() <= p.start()):
        return "no"
    if p:
        return "yes"
    return None


def pct(values: list[float]) -> str:
    return f"{100 * sum(values) / len(values):.0f}%" if values else "n/a"


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0
    s = sorted(values)
    return s[min(len(s) - 1, int(round(q * (len(s) - 1))))]


# ------------------------------------------------------------------ scoring one answer
def score(g: dict, res: dict) -> dict:
    answer = res.get("answer") or ""
    text = body_of(answer)
    facts = g["expected_facts"]
    fs = [fact_score(text, f) for f in facts]
    fscore = sum(fs) / len(fs) if fs else None
    missing = [f.get("label", f["type"]) + "=" + (json.dumps(f["value"]) if not isinstance(f["value"], str)
                                                   else f["value"])
               for f, s in zip(facts, fs) if s < 1]

    exp_v = g.get("expected_verdict")
    got_v = verdict(text)
    if exp_v is None:
        vok = None
    elif exp_v == "yes":
        vok = got_v == "yes"
    else:  # "no" and "not_found" both need a negative answer
        vok = got_v == "no"

    # Invented = not in the question and not in anything the lookups returned. (An answer that
    # lists real but unrelated advisories for a trick question fails on its verdict instead.)
    known = (g["question"] + " " + json.dumps(res.get("evidence"), default=str)).lower()
    halluc = sorted({i.upper() if i.lower().startswith("cve") else i for i in ADVISORY_RE.findall(text)
                     if i.lower() not in known})

    calls = [c.get("tool") for c in (res.get("toolCalls") or [])]
    if not g["expected_tools"] and not g["expected_intents"]:
        tool_ok = None
    elif calls:
        tool_ok = any(c in g["expected_tools"] for c in calls)
    else:
        tool_ok = res.get("intent") in g["expected_intents"]

    passed = (fscore is None or fscore >= 1) and (vok is None or vok) and not halluc
    return {"fact_score": fscore, "missing_facts": missing, "verdict_expected": exp_v, "verdict_got": got_v,
            "verdict_ok": vok, "halluc_ids": halluc, "tools_called": calls, "intent": res.get("intent"),
            "tool_ok": tool_ok, "mode": res.get("mode"), "fallback": bool(res.get("agentFallback")),
            "fallback_reason": res.get("agentFallback"), "elapsed_ms": res.get("elapsedMs"), "pass": passed}


# ------------------------------------------------------------------ summary
def summarize(rows: list[dict], title: str) -> str:
    ok = [r for r in rows if not r.get("error")]
    lines = [f"# {title}", "", f"{len(rows)} questions, {len(rows) - len(ok)} request errors", ""]

    def metrics(rs):
        f = [r["fact_score"] for r in rs if r["fact_score"] is not None]
        v = [r["verdict_ok"] for r in rs if r["verdict_ok"] is not None]
        t = [r["tool_ok"] for r in rs if r["tool_ok"] is not None]
        lat = [r["elapsed_ms"] for r in rs if r["elapsed_ms"] is not None]
        return {
            "n": len(rs),
            "pass": pct([r["pass"] for r in rs]),
            "facts": f"{100 * statistics.mean(f):.0f}%" if f else "n/a",
            "verdict": pct(v),
            "halluc": pct([bool(r["halluc_ids"]) for r in rs]),
            "tool": pct(t),
            "fallback": pct([r["fallback"] for r in rs]),
            "timeout": pct([bool(re.search(r"timed out|took longer|timeout", r.get("fallback_reason") or "", re.I))
                            for r in rs]),
            "p50": f"{percentile(lat, .5) / 1000:.1f}s" if lat else "n/a",
            "p95": f"{percentile(lat, .95) / 1000:.1f}s" if lat else "n/a",
        }

    head = ["category", "n", "pass", "facts", "verdict", "halluc", "tool", "fallback", "timeout", "p50", "p95"]
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    by = defaultdict(list)
    for r in ok:
        by[r["category"]].append(r)
    for cat, rs in [("**all**", ok), *by.items()]:
        m = metrics(rs)
        lines.append("| " + " | ".join([cat] + [str(m[k]) for k in head[1:]]) + " |")
    styles = defaultdict(list)
    for r in ok:
        if r.get("style"):
            styles[r["style"]].append(r)
    if styles:   # reworded question sets: how each phrasing style does
        lines += ["", "| style | " + " | ".join(head[1:]) + " |", "|" + "---|" * len(head)]
        for st, rs in styles.items():
            m = metrics(rs)
            lines.append("| " + " | ".join([st] + [str(m[k]) for k in head[1:]]) + " |")
    lines += ["", "pass = all SQL facts present, right yes/no verdict, no invented advisory ids. "
              "facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the "
              "right side. halluc = answers naming an advisory id absent from the evidence. "
              "tool = expected tool called (agent) or intent (structured). "
              "fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model "
              "timeout.", "",
              "## Failed questions", ""]
    for r in rows:
        if r.get("error"):
            lines.append(f"- **{r['id']}** request error: {r['error']}")
        elif not r["pass"]:
            why = []
            if r["missing_facts"]:
                why.append("missing " + "; ".join(r["missing_facts"]))
            if r["verdict_ok"] is False:
                why.append(f"verdict {r['verdict_got']} (expected {r['verdict_expected']})")
            if r["halluc_ids"]:
                why.append("invented " + ", ".join(r["halluc_ids"]))
            lines.append(f"- **{r['id']}** {r['question']}: {' | '.join(why)}")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ run
def run(args) -> None:
    golden = [json.loads(l) for l in open(args.golden, encoding="utf-8") if l.strip()]
    if args.only:
        golden = [g for g in golden if any(g["id"].startswith(p) for p in args.only.split(","))]
    if args.limit:
        golden = golden[: args.limit]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = Path(args.out or HERE / "results" / f"{args.mode}-{stamp}")
    out.mkdir(parents=True, exist_ok=True)

    client = httpx.Client(base_url=args.url, timeout=args.timeout)
    try:
        health = client.get("/api/health").json()
    except Exception as exc:
        sys.exit(f"chatbot not reachable at {args.url} ({exc}); start it first: uvicorn app.main:app --port 8000")
    snap = golden[0].get("snapshot") if golden else None
    if snap and health.get("defaultSnapshot") and snap != health["defaultSnapshot"]:
        print(f"warning: golden set was built for default snapshot {snap}, the chatbot now uses "
              f"{health['defaultSnapshot']}; rebuild it with python -m eval.build_golden", file=sys.stderr)

    rows, raw = [], []
    model_errors, stopped = 0, False
    for i, g in enumerate(golden, 1):
        t = time.time()
        try:
            r = client.post("/api/chat", json={"message": g["question"], "mode": args.mode})
            r.raise_for_status()
            res = r.json()
            s = score(g, res)
            err = None
        except Exception as exc:
            res, s, err = {}, {}, f"{type(exc).__name__}: {exc}"[:300]
        row = {"id": g["id"], "category": g["category"], "style": g.get("style"), "question": g["question"],
               "error": err,
               "sql_result": json.dumps(g["sql_result"][:6], ensure_ascii=False),
               "expected_facts": json.dumps([f["value"] for f in g["expected_facts"]], ensure_ascii=False),
               "answer": body_of(res.get("answer", "")).strip(), **s}
        if s and s.get("elapsed_ms") is None:
            row["elapsed_ms"] = int((time.time() - t) * 1000)
        rows.append(row)
        raw.append({**row, "golden": g, "response": res})
        mark = "ERR " if err else ("PASS" if s.get("pass") else "FAIL")
        print(f"[{i:2d}/{len(golden)}] {mark} {g['id']:9s} {row.get('elapsed_ms') or 0:>7} ms  {g['question'][:70]}",
              flush=True)
        # the model API itself failing (404 / quota / key) makes every later agent row a rule answer: stop early
        if MODEL_ERROR_RE.search(row.get("fallback_reason") or ""):
            model_errors += 1
        else:
            model_errors = 0
        if args.stop_after and model_errors >= args.stop_after:
            print(f"\nstopped: {model_errors} answers in a row fell back because the model API failed "
                  f"({row['fallback_reason'][:200]}). Fix the model settings and rerun.", file=sys.stderr)
            stopped = True
            break

    cols = ["id", "category", "style", "question", "pass", "fact_score", "verdict_expected", "verdict_got", "verdict_ok",
            "halluc_ids", "tool_ok", "tools_called", "intent", "mode", "fallback", "fallback_reason", "elapsed_ms",
            "missing_facts", "expected_facts", "sql_result", "answer", "error"]
    with open(out / "results.csv", "w", newline="", encoding="utf-8-sig") as f:   # utf-8-sig: Excel-friendly
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: (json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v)
                        for k, v in r.items()})
    with open(out / "results.jsonl", "w", encoding="utf-8") as f:
        for r in raw:
            f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    summary = summarize(rows, f"Eval: mode={args.mode}, {health.get('llm', '')} ({stamp})".replace(", ()", ""))
    (out / "summary.md").write_text(summary, encoding="utf-8")
    print("\n" + summary.split("## Failed")[0])
    print(f"wrote {out}/results.csv, results.jsonl, summary.md")
    if stopped:
        sys.exit(f"run stopped early after {len(rows)} of {len(golden)} questions; these numbers are not valid")


def compare(dirs: list[str]) -> None:
    """Put several runs side by side: one metrics table, plus the questions whose result differs."""
    runs = []
    for d in dirs:
        rows = [json.loads(l) for l in open(Path(d) / "results.jsonl", encoding="utf-8")]
        runs.append((Path(d).name, rows))
    print("| run | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for name, rows in runs:
        line = summarize(rows, name).splitlines()
        total = next(l for l in line if l.startswith("| **all**"))
        print(total.replace("**all**", name, 1))
    print("\nQuestions with different results:")
    ids = [r["id"] for r in runs[0][1]]
    for qid in ids:
        res = [next((r for r in rows if r["id"] == qid), {}) for _, rows in runs]
        marks = ["PASS" if r.get("pass") else "FAIL" for r in res]
        if len(set(marks)) > 1:
            print(f"  {qid:9s} " + "  ".join(f"{n}={m}" for (n, _), m in zip(runs, marks)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--mode", default="agent", choices=["agent", "rewrite", "structured"])
    ap.add_argument("--golden", default=str(HERE / "golden.jsonl"))
    ap.add_argument("--out", help="output folder (default eval/results/<mode>-<time>)")
    ap.add_argument("--limit", type=int, help="only the first N questions (a quick smoke test)")
    ap.add_argument("--only", help="comma-separated id prefixes, e.g. adv,trick")
    ap.add_argument("--timeout", type=float, default=400, help="seconds per question (agent budget is 300)")
    ap.add_argument("--stop-after", type=int, default=3,
                    help="stop after N answers in a row fell back on a model API error (0 = never stop)")
    ap.add_argument("--compare", nargs="+", metavar="RUN_DIR", help="compare finished runs instead of running")
    args = ap.parse_args()
    if args.compare:
        compare(args.compare)
    else:
        run(args)


if __name__ == "__main__":
    main()
