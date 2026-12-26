---
"livekit": patch
---

Compare `memoryview.nbytes` against the underlying buffer's byte length instead of `len(data.obj)` in `_ensure_compatible_buffer`, avoiding `TypeError` on unsized buffers (`ctypes` scalars, 0-D NumPy arrays), preserving zero-copy sharing for multi-byte and multi-dimensional writable `AudioFrame`/`VideoFrame` memoryviews, and properly detecting sliced views whose byte size equals `len(data.obj)`.
