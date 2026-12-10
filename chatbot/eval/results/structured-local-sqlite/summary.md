# Eval: mode=structured, none (20261110-234904)

50 questions, 0 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|
| **all** | 50 | 74% | 91% | 91% | 0% | 98% | 0% | 0.0s | 0.0s |
| advisory | 10 | 0% | 72% | n/a | 0% | 100% | 0% | 0.0s | 0.0s |
| app_exposure | 9 | 100% | 100% | 100% | 0% | 100% | 0% | 0.0s | 0.1s |
| affects_me | 8 | 100% | 100% | 100% | 0% | 100% | 0% | 0.0s | 0.0s |
| package | 8 | 100% | 100% | n/a | 0% | 100% | 0% | 0.0s | 0.0s |
| dependency_path | 4 | 100% | 100% | n/a | 0% | 100% | 0% | 0.0s | 0.0s |
| maintainer | 3 | 100% | 100% | n/a | 0% | 100% | 0% | 0.0s | 0.0s |
| concentration | 1 | 0% | 0% | n/a | 0% | 0% | 0% | 0.0s | 0.0s |
| overview | 2 | 100% | 100% | n/a | 0% | 100% | 0% | 0.0s | 0.0s |
| trick | 5 | 60% | n/a | 60% | 0% | n/a | 0% | 0.0s | 0.0s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned.

## Failed questions

- **adv-01** What is GHSA-rhx6-c78j-4q9w? How severe is it and which version fixes it?: missing fixed version=["0.1.12"]
- **adv-02** What is GHSA-jp82-f5mq-hwhp? How severe is it and which version fixes it?: missing fixed version=["1.6.3"]
- **adv-03** What is GHSA-hxcr-hm88-mpq6? How severe is it and which version fixes it?: missing fixed version=["3.21.10", "4.5.1"]
- **adv-04** What is GHSA-77vg-94rm-hx3p? How severe is it and which version fixes it?: missing fixed version=["5.8.1"]
- **adv-05** What is GHSA-rj75-hqrm-r3gf? How severe is it and which version fixes it?: missing package=["postcss-selector-parser"]; fixed version=["6.1.5", "7.1.6"]
- **adv-06** What is GHSA-m7pr-hjqh-92cm? How severe is it and which version fixes it?: missing fixed version=["0.31.1"]
- **adv-07** What is GHSA-f577-qrjj-4474? How severe is it and which version fixes it?: missing fixed version=["4.12.21"]
- **adv-08** What is GHSA-xhjh-pmcv-23jw? How severe is it and which version fixes it?: missing fixed version=["0.31.1"]
- **adv-09** What is GHSA-m6fv-jmcg-4jfg? How severe is it and which version fixes it?: missing fixed version=["0.19.0"]
- **adv-10** What is GHSA-c83g-rgw3-j3cx? How severe is it and which version fixes it?: missing fixed version=["4.28.7"]
- **conc-01** Which package versions do the most tracked tools depend on? Give the top 3.: missing version_key=debug@4.4.3; version_key=ms@2.1.3; version_key=semver@7.8.5
- **trick-02** Which vulnerabilities affect the npm package superfastjsonx@1.2.3?: verdict None (expected not_found)
- **trick-05** What's the weather in Boston today?: verdict None (expected not_found)
