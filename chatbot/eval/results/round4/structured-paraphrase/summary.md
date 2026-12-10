# Eval: mode=structured, ollama:qwen3:4b-instruct (20261112-092628)

44 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 44 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 4.6s | 15.8s |
| advisory | 8 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 4.6s | 4.7s |
| app_exposure | 8 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 10.9s | 11.0s |
| affects_me | 6 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 1.1s | 1.4s |
| package | 6 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 5.1s | 5.6s |
| dependency_path | 6 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 3.2s | 9.3s |
| maintainer | 6 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 4.4s | 15.8s |
| concentration | 4 | 100% | n/a | n/a | 0% | 100% | 0% | 0% | 0.1s | 0.1s |

| style | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| casual | 18 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 4.4s | 11.0s |
| terse | 13 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 4.6s | 10.9s |
| indirect | 13 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 4.4s | 10.9s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

