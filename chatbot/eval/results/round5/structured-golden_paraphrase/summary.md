# Eval: mode=structured, gemini:gemini-3.5-flash-lite (20261117-190849)

44 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 44 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| advisory | 8 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| app_exposure | 8 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| affects_me | 6 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| package | 6 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| dependency_path | 6 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| maintainer | 6 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| concentration | 4 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 0.0s | 0.0s |

| style | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| casual | 18 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| terse | 13 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| indirect | 13 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 0.0s | 0.0s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

