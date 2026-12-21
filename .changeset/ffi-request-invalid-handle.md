---
"livekit": patch
---

Raise a `RuntimeError` naming the request type when the native library rejects an FFI request. It used to be a bare `AssertionError` with no message, and under `python -O` the assert was stripped, so the caller got an empty response and an async request such as closing a text stream waited forever for its callback.
