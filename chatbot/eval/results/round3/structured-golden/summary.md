# Eval: mode=structured, ollama:qwen3:4b-instruct (20261111-164626)

50 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 50 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 3.1s | 15.8s |
| advisory | 10 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 1.4s | 15.7s |
| app_exposure | 9 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 8.5s | 22.4s |
| affects_me | 8 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 1.4s | 1.4s |
| package | 8 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 5.5s | 11.0s |
| dependency_path | 4 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 6.1s | 9.9s |
| maintainer | 3 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 6.7s | 15.8s |
| concentration | 1 | 100% | n/a | n/a | 0% | 100% | 0% | 0% | 0.1s | 0.1s |
| overview | 2 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 0.2s | 0.3s |
| trick | 5 | 100% | n/a | 100% | 0% | n/a | 0% | 0% | 0.2s | 17.9s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

