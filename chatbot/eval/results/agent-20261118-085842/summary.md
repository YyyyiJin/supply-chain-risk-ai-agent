# Eval: mode=agent, gemini:gemini-3.5-flash-lite (20261118-085842)

5 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 5 | 80% | 95% | n/a | 0% | 100% | 20% | 20% | 14.2s | 30.2s |
| advisory | 5 | 80% | 95% | n/a | 0% | 100% | 20% | 20% | 14.2s | 30.2s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

- **adv-03** What is GHSA-qv5m-9pm6-hqp3? How severe is it and which version fixes it?: missing text=MODERATE
