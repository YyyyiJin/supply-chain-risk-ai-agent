# Eval: mode=agent, ollama:qwen3:4b-instruct (20261111-142450)

15 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 15 | 87% | 90% | n/a | 0% | 93% | 53% | 0% | 23.2s | 152.7s |
| package | 8 | 88% | 88% | n/a | 0% | 88% | 75% | 0% | 27.7s | 165.4s |
| dependency_path | 4 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 15.0s | 26.5s |
| maintainer | 3 | 67% | 83% | n/a | 0% | 100% | 67% | 0% | 22.3s | 38.2s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

- **pkg-06** Which known vulnerabilities affect @nuxt/vite-builder@3.13.2?: missing id_set=["GHSA-2452-6xj8-jh47", "GHSA-648h-gw55-m2g7"]
- **mnt-03** Who maintains the npm package simple-git?: missing text=steveukx
