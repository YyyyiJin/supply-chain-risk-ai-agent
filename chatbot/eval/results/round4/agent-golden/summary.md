# Eval: mode=agent, ollama:qwen3:4b-instruct (20261112-093333)

50 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 50 | 98% | 99% | 100% | 0% | 91% | 14% | 0% | 53.2s | 157.2s |
| advisory | 10 | 100% | 100% | n/a | 0% | 100% | 10% | 0% | 75.8s | 159.2s |
| app_exposure | 9 | 89% | 96% | 100% | 0% | 78% | 11% | 0% | 95.4s | 294.2s |
| affects_me | 8 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 99.8s | 141.6s |
| package | 8 | 100% | 100% | n/a | 0% | 75% | 12% | 0% | 133.6s | 157.2s |
| dependency_path | 4 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 24.0s | 26.7s |
| maintainer | 3 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 52.4s | 53.2s |
| concentration | 1 | 100% | n/a | n/a | 0% | 100% | 100% | 0% | 65.3s | 65.3s |
| overview | 2 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 6.5s | 16.2s |
| trick | 5 | 100% | n/a | 100% | 0% | n/a | 60% | 0% | 26.0s | 54.1s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

- **app-01** Is express 4.21.1 affected by any known vulnerabilities? List the most severe ones.: missing id_set=["GHSA-27r3-jxmh-p828", "GHSA-37ch-88jc-xwx2", "GHSA-4mjr-xmp4-gh2g", "GHSA-6pq8-jhm2-2vcw", "GHSA-6rw7-vpxm-498p", "GHSA-q8mj-m7cp-5q26", "GHSA-rhx6-c78j-4q9w", "GHSA-v422-hmwv-36x6", "GHSA-w7fw-mjwx-w883"]
