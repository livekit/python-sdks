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

"""Tests for running a FrameProcessor on a worker thread (`process_in_thread`)."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextvars
import threading
import time
from types import SimpleNamespace
from typing import Any, Callable, Iterator

import pytest

from livekit import rtc
from livekit.rtc import audio_stream as audio_stream_module
from livekit.rtc._ffi_client import FfiClient
from livekit.rtc._proto import ffi_pb2 as proto_ffi

_STREAM_HANDLE = 987654321

_context_value: contextvars.ContextVar[str] = contextvars.ContextVar("value", default="unset")


class _Processor(rtc.FrameProcessor[rtc.AudioFrame]):
    def __init__(
        self, on_process: Callable[[rtc.AudioFrame], None], *, in_thread: bool = True
    ) -> None:
        self._on_process = on_process
        self._in_thread = in_thread
        self.threads: list[threading.Thread] = []
        self.active = 0
        self.max_active = 0

    @property
    def enabled(self) -> bool:
        return True

    @enabled.setter
    def enabled(self, value: bool) -> None: ...

    @property
    def process_in_thread(self) -> bool:
        return self._in_thread

    def _process(self, frame: rtc.AudioFrame) -> rtc.AudioFrame:
        self.threads.append(threading.current_thread())
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            self._on_process(frame)
            return rtc.AudioFrame.create(
                frame.sample_rate, frame.num_channels, frame.samples_per_channel * 10
            )
        finally:
            self.active -= 1

    def _close(self) -> None: ...


@pytest.fixture(autouse=True)
def _fake_native_stream(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Create streams without a native track. Frames come from `_push_frame`."""
    monkeypatch.setattr(
        rtc.AudioStream,
        "_create_owned_stream",
        lambda self: SimpleNamespace(handle=SimpleNamespace(id=_STREAM_HANDLE), info=None),
    )
    monkeypatch.setattr(
        audio_stream_module,
        "FfiHandle",
        lambda handle: SimpleNamespace(handle=handle, dispose=_push_eos),
    )
    monkeypatch.setattr(
        rtc.AudioFrame,
        "_from_owned_info",
        lambda info: rtc.AudioFrame.create(48000, 1, info.info.samples_per_channel),
    )
    yield


def _event() -> Any:
    event = proto_ffi.FfiEvent()
    event.audio_stream_event.stream_handle = _STREAM_HANDLE
    return event


def _push_frame(samples: int) -> None:
    event = _event()
    event.audio_stream_event.frame_received.frame.info.samples_per_channel = samples
    FfiClient.instance.queue.put(event)


def _push_eos() -> None:
    event = _event()
    event.audio_stream_event.eos.SetInParent()
    FfiClient.instance.queue.put(event)


def _make_stream(processor: _Processor) -> rtc.AudioStream:
    track: Any = SimpleNamespace(
        _register_audio_stream=lambda s: None, _unregister_audio_stream=lambda s: None
    )
    return rtc.AudioStream(track, noise_cancellation=processor)


async def _read(stream: rtc.AudioStream, count: int) -> list[int]:
    return [
        (await asyncio.wait_for(stream.__anext__(), timeout=5)).frame.samples_per_channel
        for _ in range(count)
    ]


async def test_event_loop_runs_while_a_frame_is_processed() -> None:
    started = threading.Event()
    release = threading.Event()

    def _block(frame: rtc.AudioFrame) -> None:
        started.set()
        # Only the event loop sets this, so it times out if _process blocks the loop.
        assert release.wait(timeout=5)

    processor = _Processor(_block)
    stream = _make_stream(processor)
    _push_frame(1)
    while not started.is_set():
        await asyncio.sleep(0.001)
    release.set()

    assert await _read(stream, 1) == [10]
    await stream.aclose()


async def test_frames_stay_in_order_and_do_not_overlap() -> None:
    processor = _Processor(lambda frame: time.sleep(0.002))
    stream = _make_stream(processor)
    for i in range(1, 21):
        _push_frame(i)

    assert await _read(stream, 20) == [i * 10 for i in range(1, 21)]
    assert processor.max_active == 1
    assert len(set(processor.threads)) == 1
    assert processor.threads[0] is not threading.current_thread()
    await stream.aclose()


async def test_processor_runs_on_the_event_loop_by_default() -> None:
    processor = _Processor(lambda frame: None, in_thread=False)
    stream = _make_stream(processor)
    _push_frame(1)

    assert await _read(stream, 1) == [10]
    assert processor.threads == [threading.current_thread()]
    assert stream._processor_executor is None
    await stream.aclose()


@pytest.mark.parametrize("error", [RuntimeError, StopIteration, concurrent.futures.CancelledError])
async def test_failed_frame_is_passed_through(error: type[Exception]) -> None:
    def _fail_first(frame: rtc.AudioFrame) -> None:
        if frame.samples_per_channel == 1:
            raise error()

    stream = _make_stream(_Processor(_fail_first))
    _push_frame(1)
    _push_frame(2)

    assert await _read(stream, 2) == [1, 20]
    await stream.aclose()


async def test_context_variables_reach_the_worker_thread() -> None:
    seen: list[str] = []
    _context_value.set("from-caller")
    stream = _make_stream(_Processor(lambda frame: seen.append(_context_value.get())))
    _push_frame(1)
    await _read(stream, 1)

    assert seen == ["from-caller"]
    await stream.aclose()


async def test_aclose_stops_the_worker_thread() -> None:
    processor = _Processor(lambda frame: None)
    stream = _make_stream(processor)
    _push_frame(1)
    await _read(stream, 1)
    worker = processor.threads[0]

    await asyncio.wait_for(stream.aclose(), timeout=5)
    await asyncio.to_thread(worker.join, 5)

    assert not worker.is_alive()
