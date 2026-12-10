# Eval: mode=agent, ollama:qwen3:4b-instruct (20261111-170150)

50 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 50 | 92% | 96% | 95% | 0% | 96% | 16% | 0% | 40.1s | 219.5s |
| advisory | 10 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 84.6s | 148.7s |
| app_exposure | 9 | 89% | 96% | 100% | 0% | 89% | 22% | 0% | 63.5s | 212.1s |
| affects_me | 8 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 68.5s | 89.3s |
| package | 8 | 88% | 88% | n/a | 0% | 88% | 25% | 0% | 155.9s | 233.8s |
| dependency_path | 4 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 24.7s | 27.3s |
| maintainer | 3 | 67% | 83% | n/a | 0% | 100% | 33% | 0% | 34.5s | 41.9s |
| concentration | 1 | 100% | n/a | n/a | 0% | 100% | 100% | 0% | 108.5s | 108.5s |
| overview | 2 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 9.6s | 21.3s |
| trick | 5 | 80% | n/a | 80% | 0% | n/a | 40% | 0% | 29.0s | 198.0s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

- **app-01** Is express 4.21.1 affected by any known vulnerabilities? List the most severe ones.: missing id_set=["GHSA-27r3-jxmh-p828", "GHSA-37ch-88jc-xwx2", "GHSA-4mjr-xmp4-gh2g", "GHSA-6pq8-jhm2-2vcw", "GHSA-6rw7-vpxm-498p", "GHSA-q8mj-m7cp-5q26", "GHSA-rhx6-c78j-4q9w", "GHSA-v422-hmwv-36x6", "GHSA-w7fw-mjwx-w883"]
- **pkg-06** Which known vulnerabilities affect @nuxt/vite-builder@3.13.2?: missing id_set=["GHSA-2452-6xj8-jh47", "GHSA-648h-gw55-m2g7"]
- **mnt-03** Who maintains the npm package simple-git?: missing text=steveukx
- **trick-04** My project uses @angular/cli 99.0.0. Is it affected by anything?: verdict yes (expected not_found)
