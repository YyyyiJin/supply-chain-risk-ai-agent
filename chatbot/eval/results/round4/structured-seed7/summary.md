# Eval: mode=structured, ollama:qwen3:4b-instruct (20261112-093010)

50 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 50 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 1.8s | 10.6s |
| advisory | 10 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 1.1s | 4.7s |
| app_exposure | 9 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 7.6s | 17.8s |
| affects_me | 8 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 1.2s | 2.1s |
| package | 8 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 6.1s | 9.3s |
| dependency_path | 4 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 6.0s | 6.3s |
| maintainer | 3 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 5.3s | 6.7s |
| concentration | 1 | 100% | n/a | n/a | 0% | 100% | 0% | 0% | 0.1s | 0.1s |
| overview | 2 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 0.3s | 0.3s |
| trick | 5 | 100% | n/a | 100% | 0% | n/a | 0% | 0% | 0.2s | 18.0s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

