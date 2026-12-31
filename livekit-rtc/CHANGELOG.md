# Changelog

## 1.5.0

### Minor Changes

- Add the `LIVEKIT_RTC_CAPTURE_LOGS` environment variable. Set it to `0` or `false` to stop forwarding native logs to Python; the native side then logs to stderr and follows `RUST_LOG`. - [#1015](https://github.com/livekit/python-sdks/pull/1015) ([@arusboost](https://github.com/arusboost))
- Update livekit-ffi to add FlexFEC support: `RoomOptions.flex_fec`, on by default, negotiates FlexFEC so published video tracks without simulcast send adaptive protection and subscribed video tracks request adaptive repairs, `LocalTrackPublication.set_fec_protection` and `RemoteTrackPublication.set_fec_protection` change a track's protection without renegotiation, and `TrackPublishOptions.fec` sets the protection a published video track starts with. - [#975](https://github.com/livekit/python-sdks/pull/975) ([@cloudwebrtc](https://github.com/cloudwebrtc))

### Patch Changes

- Bump livekit-ffi to v0.20.0. - [#1007](https://github.com/livekit/python-sdks/pull/1007) ([@github-actions[bot]](https://github.com/github-actions[bot]))
- Reduce temporary copies when combining PCM audio frames with `rtc.combine_audio_frames()`. - [#1005](https://github.com/livekit/python-sdks/pull/1005) ([@Chorispora](https://github.com/Chorispora))

## 1.4.0

### Minor Changes

- Add `RemoteTrackPublication.set_enabled()` to pause or resume subscriber-side media delivery without changing the track subscription. - [#977](https://github.com/livekit/python-sdks/pull/977) ([@zhao-xuan](https://github.com/zhao-xuan))

### Patch Changes

- Use only an `AudioFrame`'s own samples, not extra bytes past them in its buffer. - [#868](https://github.com/livekit/python-sdks/pull/868) ([@ANDROIDHASSAN](https://github.com/ANDROIDHASSAN))
- Closing an `AudioMixer` releases consumers waiting for the next frame. Iteration stops immediately once the mixer is closed or its output is exhausted. - [#876](https://github.com/livekit/python-sdks/pull/876) ([@Apeksha9389](https://github.com/Apeksha9389))
- Let `AudioMixer.end_input()` finish draining when an input stream repeatedly raises `asyncio.TimeoutError` instead of returning audio. - [#992](https://github.com/livekit/python-sdks/pull/992) ([@Chorispora](https://github.com/Chorispora))
- Prevent AVSynchronizer.clear_queue() from displaying a stale video frame that was waiting for its capture time. - [#1001](https://github.com/livekit/python-sdks/pull/1001) ([@Chorispora](https://github.com/Chorispora))
- Keep `AVSynchronizer` sending video after `reset()` is called while a frame is waiting to be sent. - [#871](https://github.com/livekit/python-sdks/pull/871) ([@ANDROIDHASSAN](https://github.com/ANDROIDHASSAN))
- Bump livekit-ffi to v0.18.0. - [#981](https://github.com/livekit/python-sdks/pull/981) ([@github-actions[bot]](https://github.com/github-actions[bot]))
- `Room.connect()` no longer leaves the connection running when its caller stops waiting. Cancelling `connect()` (for example with `asyncio.wait_for`) cannot abort the FFI request, which is already in flight, so the SDK now answers the room-event handshake and disconnects that room as soon as the native attempt completes, dropping every handle the connection owns. Previously the room stayed connected in the background with the same identity, which disconnected the next join that used the same token, and the FFI's room-event handshake was left to time out. - [#984](https://github.com/livekit/python-sdks/pull/984) ([@avesh-pathak](https://github.com/avesh-pathak))
- When a cancelled `Room.connect()` is torn down, also drop the handles carried by `text_stream_opened`, `byte_stream_opened` and `data_track_published` events that arrive before the disconnect completes. They were previously left in the native handle registry for the life of the process. - [#994](https://github.com/livekit/python-sdks/pull/994) ([@cloudwebrtc](https://github.com/cloudwebrtc))
- Fix `combine_audio_frames` sizing its output buffer by sample count instead of bytes, which allocated half the needed size and grew the buffer while copying. Also correct the function's docstring example. - [#904](https://github.com/livekit/python-sdks/pull/904) ([@NabiBukhsh-AI](https://github.com/NabiBukhsh-AI))
- `EventEmitter.once()` now raises `ValueError` for an async callback, as `.on()` already did, instead of registering a handler that never ran. Both methods also reject an instance whose class defines `async def __call__`. Code that passed an async callback to `.once()`, including `@room.once(...)` on an `async def`, now fails at registration and should use a synchronous callback that starts a task. - [#903](https://github.com/livekit/python-sdks/pull/903) ([@NabiBukhsh-AI](https://github.com/NabiBukhsh-AI))
- Stop publish_data, perform_rpc, set_metadata and the other requests that wait for an FFI callback from waking the event loop for every unrelated FFI event, such as the frames of every open AudioStream. - [#990](https://github.com/livekit/python-sdks/pull/990) ([@ARAYN7011](https://github.com/ARAYN7011))
- `LocalParticipant.set_metadata()`, `set_name()` and `set_attributes()` now raise `ParticipantError` when the update fails (for example without the `canUpdateOwnMetadata` permission), instead of returning as if it had succeeded. - [#969](https://github.com/livekit/python-sdks/pull/969) ([@cloudwebrtc](https://github.com/cloudwebrtc))
- `LocalParticipant.publish_data` now defaults `destination_identities` to `None` instead of a shared mutable `[]`, matching `send_text`, `stream_text`, `send_file` and `stream_bytes`. Passing `None` explicitly is accepted. - [#905](https://github.com/livekit/python-sdks/pull/905) ([@NabiBukhsh-AI](https://github.com/NabiBukhsh-AI))
- Return no frames from `AudioResampler.flush()` when nothing is buffered, instead of one empty frame. - [#938](https://github.com/livekit/python-sdks/pull/938) ([@ANDROIDHASSAN](https://github.com/ANDROIDHASSAN))
- Keep the final partial frame in `sine_wave_generator` so tones shorter than 100 ms also produce audio. - [#995](https://github.com/livekit/python-sdks/pull/995) ([@Chorispora](https://github.com/Chorispora))
- `AudioSource.aclose()` and `VideoSource.aclose()` now dispose the native handle in a worker thread, so they no longer block the event loop, and both sources gain a synchronous `close()`. `AudioSource.close()`, `clear_queue()` and `asyncio.run(source.aclose())` can be called from another thread: a pending `wait_for_playout()` is released on the source's own loop, and audio captured after a `clear_queue()` keeps its own playout tracking. `wait_for_playout()` no longer returns early after the source moves to a new event loop. Capturing a frame after close is now a no-op. - [#872](https://github.com/livekit/python-sdks/pull/872) ([@NabiBukhsh-AI](https://github.com/NabiBukhsh-AI))
- Return `VideoFrame.get_plane()` planes as views that keep the frame's buffer alive and stay read-only for a frame built from `bytes`. - [#870](https://github.com/livekit/python-sdks/pull/870) ([@ANDROIDHASSAN](https://github.com/ANDROIDHASSAN))
- Fix `async for` over a `VideoStream` hanging after the track ends: the stream now signals end-of-stream to its consumer and still delivers the frames buffered before it ended, including the last one when the queue is full, and `__del__` no longer raises if the stream was never fully initialized. - [#878](https://github.com/livekit/python-sdks/pull/878) ([@NabiBukhsh-AI](https://github.com/NabiBukhsh-AI))
