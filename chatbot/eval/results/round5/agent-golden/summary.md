# Eval: mode=agent, gemini:gemini-3.5-flash-lite (20261118-091122)

50 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 50 | 100% | 100% | 100% | 0% | 100% | 14% | 0% | 10.4s | 29.6s |
| advisory | 10 | 100% | 100% | n/a | 0% | 100% | 10% | 0% | 10.3s | 30.5s |
| app_exposure | 9 | 100% | 100% | 100% | 0% | 100% | 11% | 0% | 15.0s | 25.3s |
| affects_me | 8 | 100% | 100% | 100% | 0% | 100% | 25% | 0% | 8.2s | 31.9s |
| package | 8 | 100% | 100% | n/a | 0% | 100% | 12% | 0% | 14.8s | 21.5s |
| dependency_path | 4 | 100% | 100% | n/a | 0% | 100% | 25% | 0% | 10.4s | 11.4s |
| maintainer | 3 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 6.8s | 7.4s |
| concentration | 1 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 3.3s | 3.3s |
| overview | 2 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 12.3s | 12.7s |
| trick | 5 | 100% | n/a | 100% | 0% | n/a | 20% | 0% | 8.9s | 16.2s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

