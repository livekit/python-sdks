---
"livekit-rtc": patch
---

Fix `async for` over a `VideoStream` hanging after the track ends: the stream now signals end-of-stream to its consumer and still delivers the frames buffered before it ended, including the last one when the queue is full, and `__del__` no longer raises if the stream was never fully initialized.
