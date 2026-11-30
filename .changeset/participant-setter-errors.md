---
"livekit-rtc": patch
---

`LocalParticipant.set_metadata()`, `set_name()` and `set_attributes()` now raise `ParticipantError` when the update fails (for example without the `canUpdateOwnMetadata` permission), instead of returning as if it had succeeded.
