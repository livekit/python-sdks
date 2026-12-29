---
"livekit": minor
---

Add the `LIVEKIT_RTC_CAPTURE_LOGS` environment variable. Set it to `0` or `false` to stop forwarding native logs to Python; the native side then logs to stderr and follows `RUST_LOG`.
