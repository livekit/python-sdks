# Copyright 2026 LiveKit, Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from livekit import rtc
from livekit.rtc._ffi_client import FfiClient
from livekit.rtc._proto import ffi_pb2 as proto_ffi


@pytest.mark.asyncio
async def test_audio_source_aclose_releases_waiter_and_cancels_timer() -> None:
    source = rtc.AudioSource(48000, 1)
    frame = rtc.AudioFrame.create(48000, 1, 48000)
    await asyncio.wait_for(source.capture_frame(frame), timeout=5.0)

    assert source._join_fut is not None
    assert source._join_handle is not None

    await asyncio.wait_for(source.aclose(), timeout=5.0)

    assert source._ffi_handle.disposed
    assert source._join_fut is None
    assert source._join_handle is None

    # After aclose, wait_for_playout should return immediately without hanging
    await asyncio.wait_for(source.wait_for_playout(), timeout=2.0)

    # Repeated calls are idempotent
    await asyncio.wait_for(source.aclose(), timeout=2.0)


def test_audio_source_sync_close() -> None:
    source = rtc.AudioSource(48000, 1)
    assert not source._ffi_handle.disposed

    source.close()
    assert source._ffi_handle.disposed

    # Repeated close is idempotent
    source.close()


def test_audio_source_cross_thread_close() -> None:
    source = rtc.AudioSource(48000, 1)
    assert not source._ffi_handle.disposed

    t = threading.Thread(target=source.close)
    t.start()
    t.join()

    assert source._ffi_handle.disposed


@pytest.mark.asyncio
async def test_audio_source_capture_after_close_is_noop() -> None:
    source = rtc.AudioSource(48000, 1)
    source.close()

    frame = rtc.AudioFrame.create(48000, 1, 480)
    # Should safely return without error
    await asyncio.wait_for(source.capture_frame(frame), timeout=2.0)


def test_video_source_sync_close() -> None:
    source = rtc.VideoSource(640, 480)
    assert not source._ffi_handle.disposed

    source.close()
    assert source._ffi_handle.disposed

    # Repeated close is idempotent
    source.close()


@pytest.mark.asyncio
async def test_video_source_aclose_and_capture_after_close() -> None:
    source = rtc.VideoSource(640, 480)
    assert not source._ffi_handle.disposed

    await asyncio.wait_for(source.aclose(), timeout=5.0)
    assert source._ffi_handle.disposed

    # Capture after close is safely ignored
    frame = rtc.VideoFrame(
        640,
        480,
        rtc.VideoBufferType.RGBA,
        b"\x00" * (640 * 480 * 4),
    )
    source.capture_frame(frame)

    # Repeated aclose is idempotent
    await asyncio.wait_for(source.aclose(), timeout=2.0)


def test_audio_source_init_outside_loop_and_capture_in_asyncio_run() -> None:
    source = rtc.AudioSource(48000, 1)
    assert source._loop is None
    frame = rtc.AudioFrame.create(48000, 1, 480)

    async def _capture() -> None:
        await asyncio.wait_for(source.capture_frame(frame), timeout=5.0)
        assert source._loop is not None
        assert source._loop.is_running()
        await asyncio.wait_for(source.aclose(), timeout=5.0)

    asyncio.run(_capture())


def test_audio_source_cross_thread_clear_queue() -> None:
    source = rtc.AudioSource(48000, 1)
    frame = rtc.AudioFrame.create(48000, 1, 48000)

    async def _run() -> None:
        await source.capture_frame(frame)
        assert source._join_fut is not None

        t = threading.Thread(target=source.clear_queue)
        t.start()
        t.join()

        # Playout waiter should be released by cross-thread clear_queue
        await asyncio.wait_for(source.wait_for_playout(), timeout=2.0)
        await source.aclose()

    asyncio.run(_run())


def test_audio_source_cross_thread_aclose_releases_waiter() -> None:
    # The #832 workaround: while the source's loop waits for playout, another thread
    # closes the source with asyncio.run(source.aclose()). The playout future belongs to
    # the source's loop, so it must be released there. Debug mode on both loops turns a
    # release from the wrong thread into a RuntimeError, as asyncio reports it.
    source = rtc.AudioSource(48000, 1)
    frame = rtc.AudioFrame.create(48000, 1, 48000)  # 1s of audio keeps the waiter pending
    errors: list[BaseException] = []

    def _aclose_in_other_thread() -> None:
        try:
            asyncio.run(source.aclose(), debug=True)
        except BaseException as e:
            errors.append(e)

    async def _run() -> None:
        await source.capture_frame(frame)
        waiter = asyncio.ensure_future(source.wait_for_playout())
        await asyncio.sleep(0)
        assert not waiter.done()

        t = threading.Thread(target=_aclose_in_other_thread)
        t.start()
        await asyncio.to_thread(t.join)  # keep the source's loop running meanwhile

        await asyncio.wait_for(waiter, timeout=2.0)

    asyncio.run(_run(), debug=True)

    assert errors == []
    assert source._ffi_handle.disposed
    assert source._join_fut is None
    assert source._join_handle is None


def test_audio_source_clear_queue_does_not_cancel_subsequent_capture() -> None:
    source = rtc.AudioSource(48000, 1, queue_size_ms=10000)
    frame1 = rtc.AudioFrame.create(48000, 1, 48000)
    frame2 = rtc.AudioFrame.create(48000, 1, 48000)

    async def _run() -> None:
        await source.capture_frame(frame1)
        gen1 = source._capture_gen

        # Simulate clear_queue scheduled from another thread
        loop = asyncio.get_running_loop()
        loop.call_soon(source._release_waiter, gen1)

        # Capture a subsequent frame before yielding
        await source.capture_frame(frame2)
        assert source._capture_gen > gen1
        assert source._join_fut is not None

        # Allow queued clear callback to execute
        await asyncio.sleep(0.01)

        # The subsequent frame's playout future and timer must not be cleared
        assert source._join_fut is not None
        assert not source._join_fut.done()

        await source.aclose()

    asyncio.run(_run())


def test_audio_source_cross_thread_clear_then_capture_releases_cleared_waiter() -> None:
    # A waiter for cleared audio is released by the clear, even when a new frame is
    # captured on the source's loop before the clear's callback has run there.
    source = rtc.AudioSource(48000, 1, queue_size_ms=10000)
    frame_a = rtc.AudioFrame.create(48000, 1, 48000)  # 1s
    frame_b = rtc.AudioFrame.create(48000, 1, 96000)  # 2s

    async def _run() -> None:
        await source.capture_frame(frame_a)
        waiter_a = asyncio.ensure_future(source.wait_for_playout())
        await asyncio.sleep(0)

        t = threading.Thread(target=source.clear_queue)
        t.start()
        t.join()  # blocks this loop, so the clear's callback is still queued

        # Awaiting the coroutine directly runs its synchronous part before yielding.
        await source.capture_frame(frame_b)

        await asyncio.wait_for(waiter_a, timeout=0.5)

        # The replacement audio keeps its own duration, future and timer.
        assert source._join_fut is not None
        assert not source._join_fut.done()
        assert source._join_handle is not None
        assert source.queued_duration > 1.5

        await source.aclose()

    asyncio.run(_run())


def test_audio_source_capture_on_new_loop_keeps_full_frame_duration() -> None:
    # The first loop closes while its playout timer is pending, so the timer that resets
    # the backlog never runs. The idle time since then must not shorten the next frame.
    source = rtc.AudioSource(48000, 1)
    frame = rtc.AudioFrame.create(48000, 1, 4800)  # 100 ms

    async def _capture() -> None:
        await source.capture_frame(frame)

    asyncio.run(_capture())
    time.sleep(0.3)

    async def _capture_and_wait() -> None:
        await source.capture_frame(frame)
        assert source._q_size == pytest.approx(0.1)

        waiter = asyncio.ensure_future(source.wait_for_playout())
        await asyncio.sleep(0.02)
        assert not waiter.done()
        await asyncio.wait_for(waiter, timeout=2.0)
        await source.aclose()

    asyncio.run(_capture_and_wait())


def test_audio_source_native_requests_hold_the_playout_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # capture_frame() and clear_queue() submit their native request under the lock that
    # guards the playout state, so a clear cannot land between a capture's state update
    # and its submission, nor a capture between the native clear and the state reset.
    source = rtc.AudioSource(48000, 1)
    client: FfiClient = FfiClient.instance
    real_request = client.request
    lock_held: dict[str, bool] = {}

    def request(req: proto_ffi.FfiRequest) -> proto_ffi.FfiResponse:
        kind = req.WhichOneof("message")
        if kind in ("capture_audio_frame", "clear_audio_buffer"):
            lock_held[kind] = source._lock.locked()
        return real_request(req)

    monkeypatch.setattr(client, "request", request)

    async def _run() -> None:
        await source.capture_frame(rtc.AudioFrame.create(48000, 1, 480))
        source.clear_queue()
        await source.aclose()

    asyncio.run(_run())
    assert lock_held == {"capture_audio_frame": True, "clear_audio_buffer": True}


def test_audio_source_cross_thread_clear_queue_resets_queued_duration() -> None:
    source = rtc.AudioSource(48000, 1, queue_size_ms=10000)
    frame1 = rtc.AudioFrame.create(48000, 1, 48000)
    frame2 = rtc.AudioFrame.create(48000, 1, 48000)

    async def _run() -> None:
        await source.capture_frame(frame1)
        assert source.queued_duration > 0.8

        t = threading.Thread(target=source.clear_queue)
        t.start()
        t.join()

        # Queued duration should be reset immediately
        assert source.queued_duration == 0.0

        # Capture a new frame immediately after cross-thread clear
        await source.capture_frame(frame2)

        # Queued duration should reflect only the new frame (~1.0s), not ~2.0s
        assert 0.8 < source.queued_duration <= 1.05

        await source.aclose()

    asyncio.run(_run())
