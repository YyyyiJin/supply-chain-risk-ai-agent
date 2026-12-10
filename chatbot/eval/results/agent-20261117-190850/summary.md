# Eval: mode=agent, gemini:gemini-3.5-flash-lite (20261117-190850)

5 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 5 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 2.4s | 2.7s |
| advisory | 5 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 2.4s | 2.7s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

