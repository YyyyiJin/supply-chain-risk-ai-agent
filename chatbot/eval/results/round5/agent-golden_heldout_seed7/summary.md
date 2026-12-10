# Eval: mode=agent, gemini:gemini-3.5-flash-lite (20261118-094420)

50 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 50 | 92% | 98% | 95% | 0% | 100% | 32% | 8% | 11.9s | 127.9s |
| advisory | 10 | 80% | 95% | n/a | 0% | 100% | 0% | 0% | 7.1s | 17.5s |
| app_exposure | 9 | 89% | 100% | 89% | 0% | 100% | 33% | 22% | 12.3s | 137.0s |
| affects_me | 8 | 100% | 100% | 100% | 0% | 100% | 50% | 12% | 34.2s | 162.4s |
| package | 8 | 100% | 100% | n/a | 0% | 100% | 50% | 12% | 20.5s | 126.9s |
| dependency_path | 4 | 100% | 100% | n/a | 0% | 100% | 25% | 0% | 13.5s | 28.9s |
| maintainer | 3 | 100% | 100% | n/a | 0% | 100% | 67% | 0% | 23.5s | 47.4s |
| concentration | 1 | 0% | 67% | n/a | 0% | 100% | 0% | 0% | 13.3s | 13.3s |
| overview | 2 | 100% | 100% | n/a | 0% | 100% | 50% | 0% | 1.7s | 12.0s |
| trick | 5 | 100% | n/a | 100% | 0% | n/a | 20% | 0% | 8.5s | 19.7s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

- **adv-01** What is GHSA-96hv-2xvq-fx4p? How severe is it and which version fixes it?: missing text=HIGH
- **adv-07** What is GHSA-677m-j7p3-52f9? How severe is it and which version fixes it?: missing text=HIGH
- **app-09** Is eslint 10.11.0 affected by any known vulnerabilities? List the most severe ones.: verdict yes (expected no)
- **conc-01** Which package versions do the most tracked tools depend on? Give the top 3.: missing version_key=semver@7.8.5
