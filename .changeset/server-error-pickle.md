---
"livekit-api": patch
---

Make `ServerError` and `SipCallError` picklable and copyable, so an API error raised in a worker process (multiprocessing, process pools, task queues) reaches the parent instead of failing to unpickle.
