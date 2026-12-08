---
"livekit": patch
---

`Room.connect()` no longer leaves the connection running when its caller stops waiting. Cancelling `connect()` (for example with `asyncio.wait_for`) cannot abort the FFI request, which is already in flight, so the SDK now answers the room-event handshake and disconnects that room as soon as the native attempt completes, dropping every handle the connection owns. Previously the room stayed connected in the background with the same identity, which disconnected the next join that used the same token, and the FFI's room-event handshake was left to time out.
