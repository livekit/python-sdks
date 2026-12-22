---
"livekit": minor
---

Add `FrameProcessor.process_in_thread`: a processor that returns True has its frames processed on a worker thread by `AudioStream`, so an expensive `_process` no longer blocks the event loop.
