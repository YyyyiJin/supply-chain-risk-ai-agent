# Eval: mode=agent, ollama:qwen3:4b-instruct (20261111-132831)

35 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 35 | 100% | 100% | 100% | 0% | 100% | 20% | 0% | 36.8s | 109.1s |
| advisory | 10 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 41.8s | 87.8s |
| app_exposure | 9 | 100% | 100% | 100% | 0% | 100% | 22% | 0% | 50.8s | 188.7s |
| affects_me | 8 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 53.4s | 64.7s |
| concentration | 1 | 100% | n/a | n/a | 0% | 100% | 100% | 0% | 36.8s | 36.8s |
| overview | 2 | 100% | 100% | n/a | 0% | 100% | 50% | 0% | 3.7s | 12.5s |
| trick | 5 | 100% | n/a | 100% | 0% | n/a | 60% | 0% | 18.0s | 120.4s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

