---
"livekit-rtc": patch
---

`AudioSource.aclose()` and `VideoSource.aclose()` now dispose the native handle in a worker thread, so they no longer block the event loop, and both sources gain a synchronous `close()`. Closing an `AudioSource` from another thread, with `close()`, `clear_queue()` or `asyncio.run(source.aclose())`, releases a pending `wait_for_playout()` on the source's own loop. Capturing a frame after close is now a no-op.
