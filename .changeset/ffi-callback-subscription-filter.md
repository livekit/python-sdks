---
"livekit": patch
---

Stop publish_data, perform_rpc, set_metadata and the other requests that wait for an FFI callback from waking the event loop for every unrelated FFI event, such as the frames of every open AudioStream.
