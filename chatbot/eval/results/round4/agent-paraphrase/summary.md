# Eval: mode=agent, ollama:qwen3:4b-instruct (20261112-103527)

44 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 44 | 98% | 100% | 93% | 0% | 89% | 18% | 0% | 77.9s | 189.1s |
| advisory | 8 | 100% | 100% | n/a | 0% | 100% | 25% | 0% | 114.5s | 155.9s |
| app_exposure | 8 | 88% | 100% | 88% | 0% | 75% | 25% | 0% | 114.5s | 222.6s |
| affects_me | 6 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 35.0s | 81.3s |
| package | 6 | 100% | 100% | n/a | 0% | 50% | 0% | 0% | 92.2s | 111.4s |
| dependency_path | 6 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 25.3s | 90.7s |
| maintainer | 6 | 100% | 100% | n/a | 0% | 100% | 17% | 0% | 25.6s | 101.9s |
| concentration | 4 | 100% | n/a | n/a | 0% | 100% | 75% | 0% | 36.5s | 77.9s |

| style | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| casual | 18 | 94% | 100% | 83% | 0% | 83% | 22% | 0% | 73.1s | 146.7s |
| terse | 13 | 100% | 100% | 100% | 0% | 92% | 23% | 0% | 77.9s | 155.9s |
| indirect | 13 | 100% | 100% | 100% | 0% | 92% | 8% | 0% | 81.3s | 114.5s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

- **app-02-p3** is rollup v4.24.0 safe to use?: verdict None (expected yes)
