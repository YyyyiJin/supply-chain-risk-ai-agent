# Chatbot evaluation

50 questions whose correct answers come from SQL, asked to the running chatbot, scored automatically.
The report gets one table: SQL result vs. agent answer, per question and in total.

```bash
cd chatbot
python -m eval.build_golden                       # 1. questions + SQL answers -> eval/golden.jsonl
uvicorn app.main:app --port 8000                  # 2. start the chatbot (other terminal)
python -m eval.run_eval --mode structured         # 3a. baseline: rule-based, no model (seconds)
python -m eval.run_eval --mode agent              # 3b. the agent (qwen3 / Azure OpenAI; minutes)
python -m eval.run_eval --compare eval/results/structured-* eval/results/agent-*   # 4. side by side
```

Reworded questions (same facts, casual / terse / indirect phrasing) test whether the chatbot
still recognises a question asked differently:

```bash
python -m eval.build_paraphrase                   # eval/golden.jsonl -> eval/golden_paraphrase.jsonl
python -m eval.run_eval --mode agent --golden eval/golden_paraphrase.jsonl
```

`build_golden` reads the same database as the chatbot (`.env`: SQLite or Azure SQL), so rebuild
the golden set whenever the data or the backend changes. A smoke test before a long agent run:
`python -m eval.run_eval --mode agent --limit 5`.

## Question set (golden.jsonl)

| category | n | example | expected facts (from SQL) |
|---|---|---|---|
| advisory | 10 | What is GHSA-…? How severe, which version fixes it? | id, severity, package, fixed version |
| app_exposure | 9 | Is prisma 7.5.0 affected? List the most severe ones. | yes/no + 3 correct advisory ids |
| affects_me | 8 | My project uses nuxt 4.1.2. Does GHSA-… affect me? | yes/no, vulnerable package@version, fix |
| package | 8 | Which vulnerabilities affect postcss@8.4.31? | 3 correct advisory ids |
| dependency_path | 4 | Which version of esbuild does storybook 8.3.5 use? | package@version |
| maintainer | 3 | Who maintains on-headers? | npm usernames |
| concentration | 1 | Which package versions do the most tools depend on? | top 3 version keys |
| overview | 2 | How many advisories affect the tracked tools? | the number |
| trick | 5 | fake GHSA / fake package / off-topic | must say "not found", invent nothing |

Every line stores the `sql` that produced its facts (paste it into the Azure Query editor to check
by hand) and the first rows of `sql_result`.

## Metrics (summary.md)

| metric | meaning |
|---|---|
| pass | all SQL facts present, right yes/no verdict, no invented advisory id |
| facts | mean share of the SQL facts found in the answer text (the appended Sources list is ignored) |
| verdict | yes / no / not-found questions answered on the right side (read from the first 400 characters) |
| halluc | answers naming an advisory id that is in neither the question nor the evidence |
| tool | agent: called one of the expected tools; structured: parsed the right intent |
| fallback | the agent gave up (no model, timeout, ungrounded answer) and the rule-based answer was returned |
| p50 / p95 | response time |

The scorer is string matching, not an LLM judge, so it is reproducible but can miss a fact the
answer paraphrases. Read the failed questions listed at the end of `summary.md` (and the `answer`
column in `results.csv`) before quoting a number; `python -m pytest eval/test_scoring.py` tests the
scorer itself.
