# Eval: mode=structured, none (20261110-234905)

50 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|
| **all** | 50 | 74% | 91% | 91% | 0% | 98% | 0% | 0.0s | 0.0s |
| advisory | 10 | 0% | 72% | n/a | 0% | 100% | 0% | 0.0s | 0.0s |
| app_exposure | 9 | 100% | 100% | 100% | 0% | 100% | 0% | 0.0s | 0.0s |
| affects_me | 8 | 100% | 100% | 100% | 0% | 100% | 0% | 0.0s | 0.0s |
| package | 8 | 100% | 100% | n/a | 0% | 100% | 0% | 0.0s | 0.0s |
| dependency_path | 4 | 100% | 100% | n/a | 0% | 100% | 0% | 0.0s | 0.0s |
| maintainer | 3 | 100% | 100% | n/a | 0% | 100% | 0% | 0.0s | 0.0s |
| concentration | 1 | 0% | 0% | n/a | 0% | 0% | 0% | 0.0s | 0.0s |
| overview | 2 | 100% | 100% | n/a | 0% | 100% | 0% | 0.0s | 0.0s |
| trick | 5 | 60% | n/a | 60% | 0% | n/a | 0% | 0.0s | 0.0s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned.

## Failed questions

- **adv-01** What is GHSA-96hv-2xvq-fx4p? How severe is it and which version fixes it?: missing fixed version=["6.2.4", "7.5.11", "8.21.0"]
- **adv-02** What is GHSA-534h-c3cw-v3h9? How severe is it and which version fixes it?: missing fixed version=["4.4.7"]
- **adv-03** What is GHSA-mp2g-9vg9-f4cg? How severe is it and which version fixes it?: missing fixed version=["1.15.5"]
- **adv-04** What is GHSA-43fc-jf86-j433? How severe is it and which version fixes it?: missing fixed version=["0.30.3"]
- **adv-05** What is GHSA-ghr5-ch3p-vcr6? How severe is it and which version fixes it?: missing fixed version=["3.1.10"]
- **adv-06** What is GHSA-33hq-fvwr-56pm? How severe is it and which version fixes it?: missing fixed version=["5.6.3"]
- **adv-07** What is GHSA-677m-j7p3-52f9? How severe is it and which version fixes it?: missing package=["socket.io-parser"]; fixed version=["4.2.6"]
- **adv-08** What is GHSA-v2hh-gcrm-f6hx? How severe is it and which version fixes it?: missing fixed version=["2.4.3", "3.1.4"]
- **adv-09** What is GHSA-7rx3-28cr-v5wh? How severe is it and which version fixes it?: missing fixed version=["4.7.9"]
- **adv-10** What is GHSA-48hr-524c-v5w3? How severe is it and which version fixes it?: missing fixed version=["3.21.10", "4.5.1"]
- **conc-01** Which package versions do the most tracked tools depend on? Give the top 3.: missing version_key=debug@4.4.3; version_key=ms@2.1.3; version_key=semver@7.8.5
- **trick-02** Which vulnerabilities affect the npm package superfastjsonx@1.2.3?: verdict None (expected not_found)
- **trick-05** What's the weather in Boston today?: verdict None (expected not_found)
