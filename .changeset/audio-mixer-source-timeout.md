---
"livekit": patch
---

Let `AudioMixer.end_input()` finish draining when an input stream repeatedly raises `asyncio.TimeoutError` instead of returning audio.
