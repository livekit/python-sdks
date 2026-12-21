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

"""A request that is cancelled while waiting must not leak the handle its callback carries.

The FFI cannot abort a request that was sent. When the caller stops waiting
(``asyncio.wait_for``, a cancelled task, ...) the native operation still completes, and
the callback hands the client an owned handle (a data stream writer, a data track) that
nothing wraps any more. These tests run the real ``FfiQueue`` with a fake native side.
"""

from __future__ import annotations

import asyncio
import ctypes
import os
from collections.abc import Awaitable, Callable, Iterator
from types import SimpleNamespace
from typing import Any

import pytest

from livekit import rtc
from livekit.rtc._ffi_client import FfiClient, FfiQueue
from livekit.rtc._proto import ffi_pb2 as proto_ffi
from livekit.rtc._proto import handle_pb2 as proto_handle
from livekit.rtc._proto import participant_pb2 as proto_participant
from livekit.rtc.participant import LocalParticipant

ASYNC_ID = 7
HANDLE = 4242


class FakeLib:
    def __init__(self) -> None:
        self.dropped: list[int] = []

    def livekit_ffi_drop_handle(self, handle: ctypes.c_uint64) -> bool:
        self.dropped.append(handle.value)
        return True


def _local_participant() -> LocalParticipant:
    room = rtc.Room()
    return LocalParticipant(
        room._room_queue,
        proto_participant.OwnedParticipant(
            handle=proto_handle.FfiOwnedHandle(id=0),
            info=proto_participant.ParticipantInfo(sid="PA_TEST", identity="tester"),
        ),
    )


@pytest.fixture
def ffi(monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    """A fake native side: every request is answered with ``ASYNC_ID``, callbacks are manual."""
    queue = FfiQueue[proto_ffi.FfiEvent]()
    state = SimpleNamespace(queue=queue, lib=FakeLib(), requests=[], next_async_id=ASYNC_ID)

    def request(req: proto_ffi.FfiRequest) -> proto_ffi.FfiResponse:
        which = req.WhichOneof("message")
        assert which is not None
        state.requests.append(which)
        response = proto_ffi.FfiResponse()
        getattr(response, which).async_id = state.next_async_id
        state.next_async_id += 1
        return response

    monkeypatch.setattr(
        FfiClient,
        "_instance",
        SimpleNamespace(queue=queue, request=request, _pid=os.getpid(), _ffi_lib=state.lib),
    )
    yield state
    assert not queue._subscribers


def _text_open(async_id: int = ASYNC_ID, handle: int = HANDLE) -> proto_ffi.FfiEvent:
    event = proto_ffi.FfiEvent()
    event.text_stream_open.async_id = async_id
    event.text_stream_open.writer.handle.id = handle
    return event


def _byte_open(async_id: int = ASYNC_ID, handle: int = HANDLE) -> proto_ffi.FfiEvent:
    event = proto_ffi.FfiEvent()
    event.byte_stream_open.async_id = async_id
    event.byte_stream_open.writer.handle.id = handle
    return event


def _data_track(async_id: int = ASYNC_ID, handle: int = HANDLE) -> proto_ffi.FfiEvent:
    event = proto_ffi.FfiEvent()
    event.publish_data_track.async_id = async_id
    event.publish_data_track.track.handle.id = handle
    return event


Call = Callable[[LocalParticipant], Awaitable[Any]]

_CALLS: list[tuple[str, str, Callable[[], proto_ffi.FfiEvent], Call]] = [
    ("stream_text", "text_stream_open", _text_open, lambda lp: lp.stream_text(topic="t")),
    ("stream_bytes", "byte_stream_open", _byte_open, lambda lp: lp.stream_bytes(name="n")),
    (
        "publish_data_track",
        "publish_data_track",
        _data_track,
        lambda lp: lp.publish_data_track(name="name"),
    ),
]


async def _settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def _started(ffi: SimpleNamespace, lp: LocalParticipant, call: Call) -> asyncio.Task[Any]:
    task = asyncio.ensure_future(call(lp))
    while not ffi.requests:
        await asyncio.sleep(0)
    return task


@pytest.mark.parametrize("name,field,event,call", _CALLS, ids=[c[0] for c in _CALLS])
async def test_cancelled_request_drops_the_handle_of_its_late_callback(
    ffi: SimpleNamespace, name: str, field: str, event: Callable[[], proto_ffi.FfiEvent], call: Call
) -> None:
    lp = _local_participant()
    task = await _started(ffi, lp, call)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ffi.lib.dropped == []

    # the native operation completes after the caller stopped waiting
    ffi.queue.put(event())
    await _settle()

    assert ffi.lib.dropped == [HANDLE]
    assert not ffi.queue._subscribers


@pytest.mark.parametrize("name,field,event,call", _CALLS, ids=[c[0] for c in _CALLS])
async def test_callback_delivered_before_cancellation_is_not_dropped_twice(
    ffi: SimpleNamespace, name: str, field: str, event: Callable[[], proto_ffi.FfiEvent], call: Call
) -> None:
    """A callback that already won the race is owned by the result, not by the cleanup."""
    lp = _local_participant()
    task = await _started(ffi, lp, call)
    ffi.queue.put(event())
    result = await task

    # the returned object owns the handle now: it drops it exactly once, on disposal
    assert ffi.lib.dropped == []
    del result
    assert ffi.lib.dropped in ([], [HANDLE])  # GC-timing dependent; never twice
    assert not ffi.queue._subscribers


@pytest.mark.parametrize("name,field,event,call", _CALLS, ids=[c[0] for c in _CALLS])
async def test_late_callback_for_another_request_is_ignored(
    ffi: SimpleNamespace, name: str, field: str, event: Callable[[], proto_ffi.FfiEvent], call: Call
) -> None:
    lp = _local_participant()
    task = await _started(ffi, lp, call)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    ffi.queue.put(event(async_id=ASYNC_ID + 1, handle=HANDLE + 1))  # someone else's callback
    await _settle()
    assert ffi.lib.dropped == []
    assert ffi.queue._subscribers  # still waiting for ours

    ffi.queue.put(event())
    await _settle()
    assert ffi.lib.dropped == [HANDLE]
    assert not ffi.queue._subscribers


async def test_cancelled_request_with_error_callback_drops_nothing(ffi: SimpleNamespace) -> None:
    lp = _local_participant()
    task = await _started(ffi, lp, lambda lp: lp.stream_text(topic="t"))
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    failed = proto_ffi.FfiEvent()
    failed.text_stream_open.async_id = ASYNC_ID
    failed.text_stream_open.error.description = "boom"
    ffi.queue.put(failed)
    await _settle()
    assert ffi.lib.dropped == []
    assert not ffi.queue._subscribers


async def test_callback_already_queued_when_the_cancellation_lands(ffi: SimpleNamespace) -> None:
    """The callback and the cancellation reach the waiting task in the same loop iteration."""
    lp = _local_participant()
    task = await _started(ffi, lp, lambda lp: lp.stream_text(topic="t"))

    ffi.queue.put(_text_open())
    await asyncio.sleep(0)  # delivered to the waiter's queue, waiter not yet resumed
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    await _settle()

    # either the caller got the writer (and owns it) or the cleanup dropped it; never both
    assert ffi.lib.dropped in ([], [HANDLE])
    if task.cancelled():
        assert ffi.lib.dropped == [HANDLE]
    assert not ffi.queue._subscribers


async def test_many_cancelled_opens_release_every_handle(ffi: SimpleNamespace) -> None:
    lp = _local_participant()
    tasks = []
    for _ in range(20):
        ffi.requests.clear()
        tasks.append(await _started(ffi, lp, lambda lp: lp.stream_bytes(name="n")))
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    assert len(ffi.queue._subscribers) == 20

    # callbacks complete out of order, each one is released exactly once
    for i in reversed(range(20)):
        ffi.queue.put(_byte_open(async_id=ASYNC_ID + i, handle=HANDLE + i))
    await _settle()
    assert sorted(ffi.lib.dropped) == [HANDLE + i for i in range(20)]
    assert not ffi.queue._subscribers
