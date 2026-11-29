---
"livekit-rtc": patch
---

`AudioSource.aclose()` and `VideoSource.aclose()` now dispose the native handle in a worker thread, so they no longer block the event loop, and both sources gain a synchronous `close()`. `AudioSource.close()`, `clear_queue()` and `asyncio.run(source.aclose())` can be called from another thread: a pending `wait_for_playout()` is released on the source's own loop, and audio captured after a `clear_queue()` keeps its own playout tracking. `wait_for_playout()` no longer returns early after the source moves to a new event loop. Capturing a frame after close is now a no-op.
