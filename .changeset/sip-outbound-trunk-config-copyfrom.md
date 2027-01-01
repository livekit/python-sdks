---
"livekit-api": patch
---

Fix `SipService.create_sip_participant(..., outbound_trunk_config=...)` raising `AttributeError` when assigning the protobuf `trunk` message field.
