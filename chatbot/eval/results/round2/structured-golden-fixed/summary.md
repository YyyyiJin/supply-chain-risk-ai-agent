# Eval: mode=structured, ollama:qwen3:4b-instruct (20261111-132920)

15 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 15 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 6.3s | 13.3s |
| package | 8 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 7.3s | 13.3s |
| dependency_path | 4 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 6.3s | 10.0s |
| maintainer | 3 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 6.8s | 15.7s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

