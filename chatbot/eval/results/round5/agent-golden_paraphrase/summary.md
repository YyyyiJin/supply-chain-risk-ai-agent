# Eval: mode=agent, gemini:gemini-3.5-flash-lite (20261118-092612)

44 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 44 | 95% | 97% | 100% | 0% | 100% | 9% | 0% | 16.7s | 48.4s |
| advisory | 8 | 100% | 100% | n/a | 0% | 100% | 38% | 0% | 16.7s | 66.1s |
| app_exposure | 8 | 75% | 83% | 100% | 0% | 100% | 0% | 0% | 28.1s | 35.9s |
| affects_me | 6 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 12.7s | 23.8s |
| package | 6 | 100% | 100% | n/a | 0% | 100% | 17% | 0% | 24.9s | 93.8s |
| dependency_path | 6 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 18.3s | 28.6s |
| maintainer | 6 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 7.8s | 13.7s |
| concentration | 4 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 11.7s | 14.9s |

| style | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| casual | 18 | 94% | 94% | 100% | 0% | 100% | 11% | 0% | 13.7s | 35.9s |
| terse | 13 | 92% | 97% | 100% | 0% | 100% | 8% | 0% | 17.6s | 28.1s |
| indirect | 13 | 100% | 100% | 100% | 0% | 100% | 8% | 0% | 15.4s | 28.1s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

- **app-01-p1** Does cypress 13.2.0 have any known security issues?: missing id_set=["GHSA-23c5-xmqv-rm74", "GHSA-3jxr-9vmj-r5cp", "GHSA-3ppc-4f35-3m26", "GHSA-3xgq-45jj-v275", "GHSA-4mjr-xmp4-gh2g", "GHSA-52f5-9888-hmc6", "GHSA-6j4f-fj2g-mc7p", "GHSA-6pq8-jhm2-2vcw", "GHSA-6rw7-vpxm-498p", "GHSA-7pqw-9j4j-h8q3", "GHSA-7r86-cg39-jmmj", "GHSA-f886-m6hf-6m8v", "GHSA-fjxv-7rqg-78g4", "GHSA-hmw2-7cc7-3qxx", "GHSA-jmr9-qjv8-65gv", "GHSA-mh99-v99m-4gvg", "GHSA-ph9p-34f9-6g65", "GHSA-q2hr-2g5m-vwhr", "GHSA-qhr7-859c-m2p7", "GHSA-r5fr-rjxr-66jc", "GHSA-rgw5-rvv9-x895", "GHSA-v6h2-p8h4-qcjw", "GHSA-w5hq-g745-h8pq", "GHSA-w7fw-mjwx-w883", "GHSA-xxjr-mmjv-4gpg"]
- **app-01-p2** cypress@13.2.0 vulnerabilities: missing id_set=["GHSA-23c5-xmqv-rm74", "GHSA-3jxr-9vmj-r5cp", "GHSA-3ppc-4f35-3m26", "GHSA-3xgq-45jj-v275", "GHSA-4mjr-xmp4-gh2g", "GHSA-52f5-9888-hmc6", "GHSA-6j4f-fj2g-mc7p", "GHSA-6pq8-jhm2-2vcw", "GHSA-6rw7-vpxm-498p", "GHSA-7pqw-9j4j-h8q3", "GHSA-7r86-cg39-jmmj", "GHSA-f886-m6hf-6m8v", "GHSA-fjxv-7rqg-78g4", "GHSA-hmw2-7cc7-3qxx", "GHSA-jmr9-qjv8-65gv", "GHSA-mh99-v99m-4gvg", "GHSA-ph9p-34f9-6g65", "GHSA-q2hr-2g5m-vwhr", "GHSA-qhr7-859c-m2p7", "GHSA-r5fr-rjxr-66jc", "GHSA-rgw5-rvv9-x895", "GHSA-v6h2-p8h4-qcjw", "GHSA-w5hq-g745-h8pq", "GHSA-w7fw-mjwx-w883", "GHSA-xxjr-mmjv-4gpg"]
