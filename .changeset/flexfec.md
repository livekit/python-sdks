---
"livekit": minor
---

Update livekit-ffi to add FlexFEC support: `RoomOptions.flex_fec`, on by default, negotiates FlexFEC so published video tracks without simulcast send adaptive protection and subscribed video tracks request adaptive repairs, `LocalTrackPublication.set_fec_protection` and `RemoteTrackPublication.set_fec_protection` change a track's protection without renegotiation, and `TrackPublishOptions.fec` sets the protection a published video track starts with.
