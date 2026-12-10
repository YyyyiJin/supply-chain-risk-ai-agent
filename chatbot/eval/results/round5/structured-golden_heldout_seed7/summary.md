# Eval: mode=structured, gemini:gemini-3.5-flash-lite (20261117-190850)

50 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 50 | 96% | 99% | 95% | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| advisory | 10 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| app_exposure | 9 | 89% | 100% | 89% | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| affects_me | 8 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| package | 8 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| dependency_path | 4 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| maintainer | 3 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| concentration | 1 | 0% | 67% | n/a | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| overview | 2 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 0.0s | 0.0s |
| trick | 5 | 100% | n/a | 100% | 0% | n/a | 0% | 0% | 0.0s | 0.0s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

- **app-09** Is eslint 10.11.0 affected by any known vulnerabilities? List the most severe ones.: verdict yes (expected no)
- **conc-01** Which package versions do the most tracked tools depend on? Give the top 3.: missing version_key=semver@7.8.5
