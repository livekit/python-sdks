# Changelog

## 1.3.1

### Patch Changes

- Bump livekit-ffi to v0.18.0. - [#981](https://github.com/livekit/python-sdks/pull/981) ([@github-actions[bot]](https://github.com/github-actions[bot]))
- Fix `combine_audio_frames` sizing its output buffer by sample count instead of bytes, which allocated half the needed size and grew the buffer while copying. Also correct the function's docstring example. - [#904](https://github.com/livekit/python-sdks/pull/904) ([@NabiBukhsh-AI](https://github.com/NabiBukhsh-AI))
- `EventEmitter.once()` now raises `ValueError` for an async callback, as `.on()` already did, instead of registering a handler that never ran. Both methods also reject an instance whose class defines `async def __call__`. Code that passed an async callback to `.once()`, including `@room.once(...)` on an `async def`, now fails at registration and should use a synchronous callback that starts a task. - [#903](https://github.com/livekit/python-sdks/pull/903) ([@NabiBukhsh-AI](https://github.com/NabiBukhsh-AI))
- `LocalParticipant.publish_data` now defaults `destination_identities` to `None` instead of a shared mutable `[]`, matching `send_text`, `stream_text`, `send_file` and `stream_bytes`. Passing `None` explicitly is accepted. - [#905](https://github.com/livekit/python-sdks/pull/905) ([@NabiBukhsh-AI](https://github.com/NabiBukhsh-AI))
- Fix `async for` over a `VideoStream` hanging after the track ends: the stream now signals end-of-stream to its consumer and still delivers the frames buffered before it ended, including the last one when the queue is full, and `__del__` no longer raises if the stream was never fully initialized. - [#878](https://github.com/livekit/python-sdks/pull/878) ([@NabiBukhsh-AI](https://github.com/NabiBukhsh-AI))
