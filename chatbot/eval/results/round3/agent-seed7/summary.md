# Eval: mode=agent, ollama:qwen3:4b-instruct (20261111-185038)

50 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 50 | 96% | 96% | 100% | 0% | 93% | 22% | 0% | 27.6s | 161.3s |
| advisory | 10 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 27.0s | 96.6s |
| app_exposure | 9 | 100% | 100% | 100% | 0% | 78% | 22% | 0% | 46.9s | 167.9s |
| affects_me | 8 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 30.3s | 39.7s |
| package | 8 | 100% | 100% | n/a | 0% | 88% | 50% | 0% | 33.6s | 161.3s |
| dependency_path | 4 | 75% | 75% | n/a | 0% | 100% | 0% | 0% | 19.3s | 22.3s |
| maintainer | 3 | 67% | 83% | n/a | 0% | 100% | 33% | 0% | 21.4s | 34.7s |
| concentration | 1 | 100% | n/a | n/a | 0% | 100% | 100% | 0% | 86.0s | 86.0s |
| overview | 2 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 5.0s | 13.9s |
| trick | 5 | 100% | n/a | 100% | 0% | n/a | 60% | 0% | 16.0s | 236.8s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

- **path-01** Which version of minimatch does typeorm 0.3.20 use, and through which dependency path?: missing version_key=minimatch@9.0.9
- **mnt-01** Who maintains the npm package simple-git?: missing text=steveukx
