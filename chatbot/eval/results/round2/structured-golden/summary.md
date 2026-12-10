# Eval: mode=structured, ollama:qwen3:4b-instruct (20261111-131407)

50 questions, 15 request errors

| category | n | pass | facts | verdict | halluc | tool | fallback | timeout | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| **all** | 35 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 1.4s | 16.5s |
| advisory | 10 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 1.4s | 16.5s |
| app_exposure | 9 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 8.7s | 22.9s |
| affects_me | 8 | 100% | 100% | 100% | 0% | 100% | 0% | 0% | 1.4s | 1.4s |
| concentration | 1 | 100% | n/a | n/a | 0% | 100% | 0% | 0% | 0.1s | 0.1s |
| overview | 2 | 100% | 100% | n/a | 0% | 100% | 0% | 0% | 0.2s | 0.3s |
| trick | 5 | 100% | n/a | 100% | 0% | n/a | 0% | 0% | 0.3s | 18.0s |

pass = all SQL facts present, right yes/no verdict, no invented advisory ids. facts = mean share of SQL facts found. verdict = yes/no/not-found questions answered on the right side. halluc = answers naming an advisory id absent from the evidence. tool = expected tool called (agent) or intent (structured). fallback = agent gave up, rule-based answer returned; timeout = the part of those caused by a model timeout.

## Failed questions

- **pkg-01** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **pkg-02** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **pkg-03** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **pkg-04** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **pkg-05** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **pkg-06** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **pkg-07** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **pkg-08** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **path-01** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **path-02** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **path-03** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **path-04** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **mnt-01** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **mnt-02** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
- **mnt-03** request error: HTTPStatusError: Server error '500 Internal Server Error' for url 'http://127.0.0.1:8003/api/chat'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
