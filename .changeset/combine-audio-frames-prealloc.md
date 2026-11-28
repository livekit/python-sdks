---
"livekit-rtc": patch
---

Fix `combine_audio_frames` sizing its output buffer by sample count instead of bytes, which allocated half the needed size and grew the buffer while copying. Also correct the function's docstring example.
