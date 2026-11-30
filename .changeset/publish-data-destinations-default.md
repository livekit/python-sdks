---
"livekit-rtc": patch
---

`LocalParticipant.publish_data` now defaults `destination_identities` to `None` instead of a shared mutable `[]`, matching `send_text`, `stream_text`, `send_file` and `stream_bytes`. Passing `None` explicitly is accepted.
