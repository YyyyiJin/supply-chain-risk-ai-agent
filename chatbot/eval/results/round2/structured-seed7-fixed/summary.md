# Eval: mode=structured, ollama:qwen3:4b-instruct (20261111-133320)

15 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 15 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 5.3s | 6.9s |
| package | 8 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 6.1s | 9.5s |
| dependency_path | 4 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 4.9s | 6.1s |
| maintainer | 3 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 5.4s | 6.8s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

