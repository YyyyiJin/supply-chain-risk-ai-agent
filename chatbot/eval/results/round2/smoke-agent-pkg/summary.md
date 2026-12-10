# Eval: mode=agent, ollama:qwen3:4b-instruct (20261111-132732)

2 questions, 2 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

- **pkg-01** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **mnt-01** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
