# Eval: mode=agent, ollama:qwen3:4b-instruct (20261111-180437)

44 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 44 | 98% | 98% | 100% | 0% | 98% | 25% | 0% | 59.0s | 145.1s |
| advisory | 8 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 87.1s | 126.8s |
| app_exposure | 8 | 100% | 100% | 100% | 0% | 100% | 38% | 0% | 104.0s | 160.3s |
| affects_me | 6 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 29.0s | 65.3s |
| package | 6 | 100% | 100% | n/a | 0% | 83% | 33% | 0% | 94.6s | 150.8s |
| dependency_path | 6 | 83% | 83% | n/a | 0% | 100% | 0% | 0% | 20.0s | 71.7s |
| maintainer | 6 | 100% | 100% | n/a | 0% | 100% | 67% | 0% | 19.2s | 44.2s |
| concentration | 4 | 100% | n/a | n/a | 0% | 100% | 50% | 0% | 61.9s | 80.7s |

| style | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| casual | 18 | 100% | 100% | 100% | 0% | 100% | 28% | 0% | 55.4s | 150.8s |
| terse | 13 | 92% | 92% | 100% | 0% | 100% | 38% | 0% | 59.0s | 130.7s |
| indirect | 13 | 100% | 100% | 100% | 0% | 92% | 8% | 0% | 53.0s | 109.8s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

- **path-02-p2** @eslint/plugin-kit version in eslint 9.12.0: missing version_key=@eslint/plugin-kit@0.2.8
