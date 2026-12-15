---
"livekit": patch
---

Release the native handle of a cancelled `stream_text()`, `stream_bytes()` or `publish_data_track()`. The request cannot be aborted once it is sent, so when the caller stopped waiting (`asyncio.wait_for`, a cancelled task) the writer or data track it opened was left in the native handle registry for the life of the process.
