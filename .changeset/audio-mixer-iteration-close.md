---
"livekit": patch
---

Closing an `AudioMixer` releases consumers waiting for the next frame. Iteration stops immediately once the mixer is closed or its output is exhausted.
