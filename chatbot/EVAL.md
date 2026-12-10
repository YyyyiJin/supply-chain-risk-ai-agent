# Chatbot accuracy evaluation

How the chatbot's answers are checked against the data, the results of rounds 2-4 (latest: round 4, 2026-11-12, §8),
what still goes wrong, and what would raise the score. The commands and metric definitions are in
[eval/README.md](eval/README.md); this file is the write-up.

## 1. Method

1. **Golden questions from SQL.** `eval/build_golden.py` samples 50 questions from the live
   database the chatbot reads (Azure SQL in round 2). Each question carries the SQL that produced
   its expected facts, so every expected answer can be re-checked by hand in the Azure Query editor.
   Mix: advisory lookups 10, app exposure 9, "does advisory X affect my app version" 8, package
   vulnerabilities 8, dependency paths 4, maintainers 3, concentration 1, overview 2, and 5 trick
   questions with no answer in the data (fake GHSA id, fake package, off-topic).
2. **Three question sets.**
   - `golden`: the 50 questions above (default seed).
   - `golden_seed7`: a second, independent sample of 50 (`--seed 7`), a held-out check that fixes
     were not tuned to one sample.
   - `golden_paraphrase`: 44 rewordings of the golden questions (casual 18, terse 13, indirect 13),
     all in English, same facts, which test whether the chatbot still understands a question asked differently.
3. **Two answer modes.**
   - `structured`: rule-based intent parser and templated answer, no LLM. This is the baseline.
   - `agent`: the LLM (qwen3:4b-instruct on Ollama, `num_ctx` 8192) picks tools and writes the
     answer. If it fails (no tool call, timeout, or an answer naming versions/ids/commands that no
     tool returned) the rule-based answer is returned instead and the question counts as a
     **fallback**.
4. **Automatic scoring, no LLM judge** (`eval/run_eval.py`). Per question:
   - `facts`: share of SQL facts found in the answer text
   - `verdict`: yes / no / not-found side, read from the first 400 characters
   - `halluc`: answer names an advisory id that is in neither the question nor the evidence
   - `tool`: the agent called an expected tool (structured: parsed the right intent)
   - **pass** = all facts present, right verdict, no invented id

   String matching is reproducible but can miss a fact the answer phrases differently, so every
   failure below was read by hand and marked as a real error or a scorer miss.

## 2. Results (round 2)

Outputs: `eval/results/round2/` (`structured-*`, `agent-*`; the `*-fixed` folders are the
package / dependency-path / maintainer questions re-run after the timezone fix in §4).

| mode | set | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| structured | golden | 50 | **100%** | 100% | 100% | 0% | 100% | 0% | 0% | 3.3s | 16.5s |
| structured | paraphrase | 44 | **100%** | 100% | 100% | 0% | 100% | 0% | 0% | 4.6s | 16.1s |
| structured | seed7 | 50 | **100%** | 100% | 100% | 0% | 100% | 0% | 0% | 2.0s | 10.6s |
| agent | golden | 50 | **96%** | 96% | 100% | 0% | 98% | 30% | 0% | 26.6s | 152.7s |
| agent | paraphrase | 44 | **91%** | 100% | 71% | 0% | 93% | 27% | 0% | 57.7s | 144.0s |

Agent seed7 was not run in round 2 (about 40 min of model time).

Agent golden by category: advisory, app_exposure, affects_me, concentration, overview and trick are
35/35; dependency_path 4/4; package 7/8; maintainer 2/3. Agent paraphrase: casual, terse and
third-style phrasings of package / path / maintainer questions are all 18/18.

**No hallucinated advisory ids in any run.** The grounding check plus the rule-based fallback mean
a weak model answer is replaced, not shown.

## 3. Failed questions

| id | set | question | verdict | why |
|---|---|---|---|---|
| pkg-06 | agent golden | Which known vulnerabilities affect @nuxt/vite-builder@3.13.2? | **real error** | The agent called `app_exposure` (whole dependency tree, 54 advisories) instead of `package_info`, listed the most severe tree advisories, and missed the package's own 2 (GHSA-2452-6xj8-jh47, GHSA-648h-gw55-m2g7). |
| mnt-03 | agent golden | Who maintains the npm package simple-git? | **real error** | SQL has 2 maintainers (simple-git, steveukx); the answer names only "simple-git" and calls it the sole maintainer. |
| app-02-p4 | agent paraphrase | (non-English rewording of "does rollup 4.24.0 have known vulnerabilities?") | scorer miss | The answer opened with a non-English "yes, it has known vulnerabilities" and gave the right advisory and fix. |
| aff-01-p2 | agent paraphrase | GHSA-rhx6-c78j-4q9w impact on express@4.21.1? | scorer miss | The answer opens "GHSA-rhx6-c78j-4q9w affects express@4.21.1", with the correct path and fix. |
| aff-01-p3 | agent paraphrase | (non-English rewording of "we use express 4.21.1, does GHSA-rhx6-c78j-4q9w affect us?") | scorer miss | Non-English "yes, it affects express@4.21.1". |
| aff-02-p3 | agent paraphrase | (non-English rewording of "we use rollup 4.24.0, does GHSA-mw96-cpmx-2vgc affect us?") | scorer miss | Non-English "yes, it is affected". |

The verdict detector (`POS` in `eval/run_eval.py`) only knows English markers such as "yes", "is
affected" and "vulnerable". With the four scorer misses counted correctly, agent paraphrase is
44/44, and the agent's only real errors are pkg-06 and mnt-03 (48/50 on golden).

**Why the agent falls back** (golden 15/50, paraphrase 12/44):

| reason | golden | paraphrase |
|---|---|---|
| the model answered without calling any tool | 10 | 6 |
| the answer named versions/commands no tool returned (e.g. `npm overrides`, `npm audit`, made-up versions) | 4 | 6 |
| the timezone bug below (on the old server; the fallback answer still passed) | 1 | 0 |

Fallbacks are not wrong answers (the rule-based answer passes), but each one means the user gets
the template instead of the model's explanation, and costs time.

## 4. Bug found during the evaluation

On Azure SQL every package / dependency-path / maintainer question returned HTTP 500:
`engine.py` `_maintenance` subtracted a time-zone-less `last_published_at` (Azure SQL `datetime2`)
from `datetime.now(timezone.utc)`. It now treats a timestamp without a time zone as UTC. The bug was
there before round 2 and showed up only on the Azure backend.

## 5. How to raise the accuracy

Ordered by expected gain per effort.

| # | change | where | expected effect |
|---|---|---|---|
| 1 | Teach the verdict detector the missing phrasings: English "X affects Y" (round 3 instead made answers and the eval set English-only, see §7); add the answers above as cases in `eval/test_scoring.py` | `eval/run_eval.py` `POS` / `NEG` | agent paraphrase 91% → 100% (scorer only, no chatbot change) |
| 2 | Disambiguate "which advisories affect X version": `app_exposure` only when X is one of the 20 tracked tools; any other `package@version` goes to `package_info` | `app/chatbot/agent.py` `SYSTEM_PROMPT` (and the tool descriptions) | fixes pkg-06 |
| 3 | Maintainer answers must list every maintainer from the tool result (or the answer template appends the full list) | `agent.py` rules / `answer.py` | fixes mnt-03 |
| 4 | When the model's first turn has no tool call, nudge it once ("call a tool first") instead of falling back right away | `agent.py` loop before `AgentFallback("…without looking anything up")` | about 10 of the 15 golden fallbacks become model answers |
| 5 | Put the commands the answer may use (`npm ls <pkg>`, `npm update <pkg>`, upgrade the tool) into the tool results, and tell the model that `overrides` / `npm audit` are not available | `tools.py` / `SYSTEM_PROMPT` | fewer ungrounded-answer fallbacks |
| 6 | Latency: keep the model loaded (`OLLAMA_KEEP_ALIVE`), cap answer length, or use a larger hosted model (Azure OpenAI) for the agent | `.env` / `llm.py` | p95 is 145-150 s with the 4B local model |
| 7 | Run agent mode on `golden_seed7` after changes 2-5 | eval only | held-out check that the fixes generalise |

Changes 1-3 are small and target the only failures seen; 4-5 reduce fallbacks; 6 is about speed,
not correctness.

## 6. Reproducing round 2

```bash
cd chatbot
uvicorn app.main:app --port 8003            # chatbot with the code under test
R=eval/results/round2
python -m eval.build_golden --out $R/golden.jsonl
python -m eval.build_golden --seed 7 --out $R/golden_seed7.jsonl
python -m eval.build_paraphrase --golden $R/golden.jsonl --out $R/golden_paraphrase.jsonl
python -m eval.run_eval --url http://127.0.0.1:8003 --mode structured --golden $R/golden.jsonl --out $R/structured-golden
python -m eval.run_eval --url http://127.0.0.1:8003 --mode agent --golden $R/golden.jsonl --out $R/agent-golden --timeout 300
```

`--only pkg,path,mnt` runs a subset of categories; `--limit 3` is a smoke test.

## 7. Round 3

Same database and model as round 2 (qwen3:4b-instruct on Ollama), same three question sets
(`eval/results/round2/golden*.jsonl`), run on the new code. Outputs: `eval/results/round3/`.

### Changes since round 2

| change | where |
|---|---|
| Lookup reminder: when the model's first turn has no tool call it is told once to look the facts up before falling back | `app/chatbot/agent.py` |
| Package-vs-tool guard: `app_exposure` on an npm package that is not one of the 20 tracked tools returns an error that points the model to `package_info`; the routing rules in the system prompt say the same | `app/chatbot/tools.py`, `agent.py` |
| Full maintainer list: the prompt asks for every maintainer username in the result, not just one | `agent.py` |
| English only: both system prompts say "Always answer in English"; the non-English parser keywords, greetings, prompt hint and scorer markers were removed | `agent.py`, `answer.py`, `parse.py`, `engine.py`, `eval/run_eval.py` |
| English-only eval set: the third paraphrase style is now indirect English ("Our team is still on vite 5.4.9. Should we be worried about any advisories?"), so the reworded set is casual 18 / terse 13 / indirect 13 | `eval/build_paraphrase.py`, regenerated `golden_paraphrase.jsonl` |

### Results

| mode | set | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| structured | golden | 50 | **100%** | 100% | 100% | 0% | 100% | 0% | 0% | 3.1s | 15.8s |
| structured | paraphrase | 44 | **100%** | 100% | 100% | 0% | 100% | 0% | 0% | 4.6s | 15.7s |
| structured | seed7 | 50 | **100%** | 100% | 100% | 0% | 100% | 0% | 0% | 1.8s | 10.4s |
| agent | golden | 50 | **92%** | 96% | 95% | 0% | 96% | 16% | 0% | 40.1s | 219.5s |
| agent | paraphrase | 44 | **98%** | 98% | 100% | 0% | 98% | 25% | 0% | 59.0s | 145.1s |
| agent | seed7 | 50 | **96%** | 96% | 100% | 0% | 93% | 22% | 0% | 27.6s | 161.3s |

Agent paraphrase by style: casual 18/18, terse 12/13, indirect 13/13.
**No hallucinated advisory ids in any run.**

### Why the agent falls back

| reason | golden | paraphrase | seed7 |
|---|---|---|---|
| the model answered without calling any tool (even after the reminder) | 4 | 4 | 7 |
| the answer named versions/commands no tool returned (`npm overrides`, `npm update`, `npm ls <pkg>`, made-up versions) | 4 | 7 | 4 |
| **total** | 8/50 | 11/44 | 11/50 |

All fallback answers passed (the rule-based answer is returned). The no-tool cases are mostly
maintainer and trick questions; the ungrounded cases are mostly app-exposure answers that add
upgrade advice with commands or versions the tools did not return.

### Remaining failures

| id | set | verdict | why |
|---|---|---|---|
| app-01 | agent golden | scorer miss | Says "affected by 9 active advisories" and details the most severe ones, as the question asks; the scorer wants all 9 ids listed. |
| pkg-06 | agent golden | real error | Called `app_exposure(nuxt 3.13.2)` instead of `package_info(@nuxt/vite-builder)`; the guard does not fire because "nuxt" is a tracked tool. |
| mnt-03 | agent golden | real error | Called `maintainer_risk(maintainer="simple-git")` (a maintainer with the same name as the package) instead of `package_info`, so steveukx is missing. |
| trick-04 | agent golden | real error | `@angular/cli 99.0.0` does not exist; the model re-asked `app_exposure` for 18.2.9 and answered "yes, affected" instead of "not found". |
| path-02-p2 | agent paraphrase (terse) | real error | "@eslint/plugin-kit version in eslint 9.12.0": the model passed `version: 9.12.0` (the tool's version) to `package_info` and concluded the package is not used; the right answer is 0.2.8. |
| path-01 | agent seed7 | real error | Passed `version: "latest"` to `dependency_paths`, which matched nothing, and said typeorm 0.3.20 does not use minimatch (it uses 9.0.9). |
| mnt-01 | agent seed7 | real error | Same as mnt-03 (simple-git package vs maintainer). |

### Round 2 vs round 3

| mode | set | round 2 | round 3 | note |
|---|---|---|---|---|
| structured | golden / paraphrase / seed7 | 100 / 100 / 100% | 100 / 100 / 100% | unchanged |
| agent | golden | 96% (48/50), fallback 30% | 92% (46/50), fallback 16% | fewer fallbacks; pkg-06 and mnt-03 still fail, trick-04 is a new error |
| agent | paraphrase | 91% (40/44), fallback 27% | 98% (43/44), fallback 25% | round 2 misses were scorer misses on non-English answers; the set is now English-only, so the numbers are not strictly comparable |
| agent | seed7 | not run | 96% (48/50), fallback 22% | first held-out agent run |

The lookup reminder roughly halved fallbacks on golden (15 → 8). The package-vs-tool guard and
the maintainer rule did not fix their target questions: in both the model picked a call that is
valid on its face (a tracked tool, an existing maintainer name). Next steps: when the question
names a `package@version` that is not a tracked tool, have the parser pre-route to `package_info`;
for "who maintains X" always call `package_info(X)`; reject `version: "latest"` and versions equal
to the tool's own version in `dependency_paths` / `package_info`; make `app_exposure` return
not-found for an uncovered version instead of letting the model retry with a covered one.

## 8. Round 4

Same database, model (qwen3:4b-instruct on Ollama) and question sets (`eval/results/round2/golden*.jsonl`)
as rounds 2 and 3, run on the new code. Outputs: `eval/results/round4/`. The scorer is unchanged.

### Changes since round 3: code-level corrections of tool calls

Round 3 showed that prompt rules alone do not stop a small model from picking a call that looks valid
(a tracked tool, an existing maintainer name, a real version). Round 4 corrects such calls in code,
using what the rule-based parser reads from the user's question (`ToolBox(question=...)`):

| correction | fixes | where |
|---|---|---|
| `app_exposure` when the question names an npm package but no tracked tool → rerouted to `package_info(package, version)` | pkg-06 (`@nuxt/vite-builder@3.13.2` looked up as the nuxt tool) | `tools.py` `_correct` |
| `maintainer_risk(X)` when X is a package named in the question (and not the maintainer asked about) → `package_info(X)` | mnt-03 / seed7 mnt-01 (simple-git package vs the maintainer `simple-git`) | `tools.py` `_correct` |
| `app_exposure`: the version the user wrote wins over the model's; a version newer than every covered version returns "not in the data (newest covered version: …)" instead of answering for another version | trick-04 (`@angular/cli 99.0.0`) | `tools.py` `_check_app_version` |
| `package_info` / `dependency_paths`: a version that is not a stored version of the package (`"latest"`, the tool's own version) is dropped unless the user wrote it | path-02-p2 (`@eslint/plugin-kit` given eslint's 9.12.0), seed7 path-01 (`minimatch` given `"latest"`) | `tools.py` `_package_version` |
| Prompt rule: if a tool says a version or package was not found, say so; do not answer for another version | trick-04 | `agent.py` |

Unit tests for each correction: `tests/test_agent.py` (round 4 block).

### Results

| mode | set | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| structured | golden | 50 | **100%** | 100% | 100% | 0% | 100% | 0% | 0% | 3.2s | 15.9s |
| structured | paraphrase | 44 | **100%** | 100% | 100% | 0% | 100% | 0% | 0% | 4.6s | 15.8s |
| structured | seed7 | 50 | **100%** | 100% | 100% | 0% | 100% | 0% | 0% | 1.8s | 10.6s |
| agent | golden | 50 | **98%** | 99% | 100% | 0% | 91% | 14% | 0% | 53.2s | 157.2s |
| agent | paraphrase | 44 | **98%** | 100% | 93% | 0% | 89% | 18% | 0% | 77.9s | 189.1s |
| agent | seed7 | 50 | **98%** | 98% | 95% | 0% | 91% | 20% | 0% | 30.5s | 90.4s |

Agent paraphrase by style: casual 17/18, terse 13/13, indirect 13/13.
**No hallucinated advisory ids in any run.**

The `tool` column fell (golden 96% → 91%) although more answers pass: it records the tool the *model*
chose, before the correction. pkg-02 and pkg-06 called `app_exposure`, were rerouted to `package_info`
and answered correctly, but still count as a wrong tool choice. Some app-exposure questions are also
answered via `package_info` on the tool's own npm package (e.g. rollup, typeorm), which passes but is
not the expected tool.

### Why the agent falls back

| reason | golden | paraphrase | seed7 |
|---|---|---|---|
| the model answered without calling any tool (even after the reminder) | 4 | 1 | 8 |
| the answer named versions/commands no tool returned (`npm overrides`, `npm update`, `npm config`, made-up versions) | 3 | 7 | 2 |
| **total** | 7/50 | 8/44 | 10/50 |

All fallback answers passed (the rule-based answer is returned).

### Remaining failures

| id | set | verdict | why |
|---|---|---|---|
| app-01 | agent golden | real error (answer) | Lists 2 advisories as "the most severe" and says there are two HIGH ones; there are three HIGH. The scorer already asks for only 3 of the 9 ids (`need = min(3, n)`, as eval/README.md says), so this is not a scorer issue and the scorer was left unchanged. |
| app-02-p3 | agent paraphrase (casual) | scorer miss | "is rollup v4.24.0 safe to use?" → "No, rollup@4.24.0 is not safe to use" with the right advisory; the verdict detector has no marker for "not safe", so the verdict reads as none. |
| app-08 | agent seed7 | real error (model) | `app_exposure(@angular/cli 18.2.9)` returned 22 advisories, then the model also called `package_info(@angular/cli)` (the npm package itself has no direct advisories) and answered "no known vulnerabilities". Not caused by the corrections: the first call returned the right result. Passed in round 3 via the rule-based fallback. |

### Round 2 vs 3 vs 4 (agent)

| set | round 2 | round 3 | round 4 | note |
|---|---|---|---|---|
| golden | 96% (48/50), fallback 30% | 92% (46/50), fallback 16% | **98% (49/50)**, fallback 14% | pkg-06, mnt-03, trick-04 fixed by the corrections |
| paraphrase | 91% (40/44), fallback 27% | 98% (43/44), fallback 25% | **98% (43/44)**, fallback 18% | path-02-p2 fixed; the new miss is a scorer miss |
| seed7 | not run | 96% (48/50), fallback 22% | **98% (49/50)**, fallback 20% | path-01 and mnt-01 fixed; app-08 is a new model error |

Structured mode stays at 100% on all three sets in every round. All 6 real errors from round 3 now
pass. app-01, labelled a scorer miss in round 3, is on a closer reading a real answer miss (see above).
Across the 144 agent questions, 2 real errors (app-01, seed7 app-08) and 1 scorer miss remain.

### Next steps

- Add "not safe" / "unsafe" to the scorer's positive verdict markers, with a case in `eval/test_scoring.py` (fixes app-02-p3; scorer only).
- When the question names a tracked tool, reroute `package_info(<tool name>)` to `app_exposure`, or tell the model the tool result is the tool's own package, not its dependency tree (app-08).
- Record the corrected tool name next to the model's choice in `toolCalls`, so the `tool` metric shows both.
- Fallbacks are still 14-20%, mostly no-tool answers on trick and maintainer questions and upgrade advice with commands the tools did not return.

Reproduce: start `uvicorn app.main:app --port 8003` on this code and run the commands in §6 with
`R=eval/results/round2` and `--out eval/results/round4/<mode>-<set>`.
