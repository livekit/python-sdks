---
"livekit": patch
---

When a cancelled `Room.connect()` is torn down, also drop the handles carried by `text_stream_opened`, `byte_stream_opened` and `data_track_published` events that arrive before the disconnect completes. They were previously left in the native handle registry for the life of the process.
