# Eval: mode=agent, ollama:qwen3:4b-instruct (20261112-113109)

50 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 50 | 98% | 98% | 95% | 0% | 91% | 20% | 0% | 30.5s | 90.4s |
| advisory | 10 | 100% | 100% | n/a | 0% | 100% | 10% | 0% | 24.6s | 90.4s |
| app_exposure | 9 | 89% | 88% | 89% | 0% | 67% | 0% | 0% | 41.2s | 79.0s |
| affects_me | 8 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 35.3s | 88.7s |
| package | 8 | 100% | 100% | n/a | 0% | 88% | 62% | 0% | 29.7s | 109.5s |
| dependency_path | 4 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 17.2s | 23.0s |
| maintainer | 3 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 36.8s | 56.6s |
| concentration | 1 | 100% | n/a | n/a | 0% | 100% | 100% | 0% | 41.1s | 41.1s |
| overview | 2 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 4.9s | 13.0s |
| trick | 5 | 100% | n/a | 100% | 0% | n/a | 60% | 0% | 15.7s | 35.8s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

- **app-08** Is @angular/cli 18.2.9 affected by any known vulnerabilities? List the most severe ones.: missing id_set=["GHSA-23hp-3jrh-7fpw", "GHSA-2g4f-4pwh-qvx6", "GHSA-34x7-hfp2-rc4v", "GHSA-3g3m-2fjr-6pw4", "GHSA-3v7f-55p6-f55p", "GHSA-52f5-9888-hmc6", "GHSA-52v5-jr5w-gjxr", "GHSA-83g3-92jg-28cx", "GHSA-8qq5-rm4j-mr97", "GHSA-8x88-c5mf-7j5w", "GHSA-9ppj-qmqm-q256", "GHSA-c2c7-rcm5-vvqj", "GHSA-g3hv-75wg-m249", "GHSA-gvwx-54wh-qm9j", "GHSA-jfc7-64v2-mr8c", "GHSA-ph9p-34f9-6g65", "GHSA-qffp-2rhf-9h96", "GHSA-r292-9mhp-454m", "GHSA-r6q2-hw4h-h46w", "GHSA-vmf3-w455-68vh", "GHSA-w4pp-8pjf-rmxw", "GHSA-w8wr-v893-vjvp"] | verdict no (expected yes)
