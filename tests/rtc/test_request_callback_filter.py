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

"""Requests that wait for one FFI callback must not be woken by unrelated FFI events.

``FfiQueue.put`` runs on the native callback thread and schedules every event a
subscriber's filter accepts onto that subscriber's event loop. A call that waits for its
callback with an unfiltered subscription therefore costs one loop wakeup per FFI event,
including every frame event of every open AudioStream. These tests run the real
``FfiQueue`` with a fake native side and count the wakeups.
"""

import asyncio
import tempfile
from collections.abc import Awaitable, Callable, Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from livekit import rtc
from livekit.rtc._ffi_client import FfiClient, FfiQueue
from livekit.rtc._proto import ffi_pb2 as proto_ffi
from livekit.rtc._proto import handle_pb2 as proto_handle
from livekit.rtc._proto import participant_pb2 as proto_participant
from livekit.rtc.data_stream import BaseStreamWriter
from livekit.rtc.participant import LocalParticipant

ASYNC_ID = 7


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
    """A fake native side: every request is answered with ``ASYNC_ID`` and no callback."""
    queue = FfiQueue[proto_ffi.FfiEvent]()
    state = SimpleNamespace(queue=queue, requests=[], on_request=None)

    def request(req: proto_ffi.FfiRequest) -> proto_ffi.FfiResponse:
        which = req.WhichOneof("message")
        assert which is not None
        state.requests.append(which)
        response = proto_ffi.FfiResponse()
        response_field = _RESPONSE_FIELD.get(which, which)
        getattr(response, response_field).async_id = ASYNC_ID
        if state.on_request is not None:
            state.on_request(req, response)
        return response

    # A different PID prevents synthetic handles from being dropped natively.
    monkeypatch.setattr(
        FfiClient, "_instance", SimpleNamespace(queue=queue, request=request, _pid=-1)
    )
    yield state
    assert not queue._subscribers


# request message -> field of the FfiResponse that carries its async_id
_RESPONSE_FIELD = {
    "publish_sip_dtmf": "publish_sip_dtmf",
    "set_local_metadata": "set_local_metadata",
}

Call = Callable[[LocalParticipant], Awaitable[Any]]

# name, FfiEvent field of the callback, call
_CALLS: list[tuple[str, str, Call]] = [
    ("publish_data", "publish_data", lambda lp: lp.publish_data(b"x")),
    ("publish_dtmf", "publish_sip_dtmf", lambda lp: lp.publish_dtmf(code=1, digit="1")),
    (
        "publish_transcription",
        "publish_transcription",
        lambda lp: lp.publish_transcription(
            rtc.Transcription(participant_identity="p", track_sid="TR_x", segments=[])
        ),
    ),
    (
        "perform_rpc",
        "perform_rpc",
        lambda lp: lp.perform_rpc(destination_identity="d", method="m", payload=""),
    ),
    ("set_metadata", "set_local_metadata", lambda lp: lp.set_metadata("m")),
    ("set_name", "set_local_name", lambda lp: lp.set_name("n")),
    ("set_attributes", "set_local_attributes", lambda lp: lp.set_attributes({"a": "b"})),
    ("send_text", "send_text", lambda lp: lp.send_text("hi", topic="t")),
    ("send_bytes", "send_bytes", lambda lp: lp.send_bytes(b"hi", topic="t")),
    ("publish_data_track", "publish_data_track", lambda lp: lp.publish_data_track(name="name")),
]


def _other_events(callback_field: str) -> list[proto_ffi.FfiEvent]:
    """Events a call waiting on ``callback_field`` / ``ASYNC_ID`` has no use for."""
    audio = proto_ffi.FfiEvent()
    audio.audio_stream_event.stream_handle = 1
    room = proto_ffi.FfiEvent()
    room.room_event.SetInParent()
    # same kind of callback, but for another request
    other = proto_ffi.FfiEvent()
    getattr(other, callback_field).async_id = ASYNC_ID + 1
    # a different kind of callback that happens to carry the same async_id
    wrong_kind = proto_ffi.FfiEvent()
    wrong_kind.capture_audio_frame.async_id = ASYNC_ID
    return [audio, room, other, wrong_kind] * 25


def _callback(callback_field: str) -> proto_ffi.FfiEvent:
    event = proto_ffi.FfiEvent()
    getattr(event, callback_field).async_id = ASYNC_ID
    return event


@pytest.mark.parametrize("name,callback_field,call", _CALLS, ids=[c[0] for c in _CALLS])
async def test_request_only_wakes_for_its_own_callback(
    ffi: SimpleNamespace, name: str, callback_field: str, call: Call
) -> None:
    lp = _local_participant()
    task = asyncio.ensure_future(call(lp))
    await asyncio.sleep(0)
    assert not task.done()
    assert len(ffi.queue._subscribers) == 1

    loop = asyncio.get_running_loop()
    with patch.object(loop, "call_soon_threadsafe", wraps=loop.call_soon_threadsafe) as schedule:
        for event in _other_events(callback_field):
            ffi.queue.put(event)
    # none of these may cost the event loop a wakeup
    assert schedule.call_count == 0
    await asyncio.sleep(0)
    assert not task.done()

    ffi.queue.put(_callback(callback_field))
    await asyncio.wait_for(task, 1)


@pytest.mark.parametrize("name,callback_field,call", _CALLS, ids=[c[0] for c in _CALLS])
async def test_request_receives_callback_sent_before_request_returns(
    ffi: SimpleNamespace, name: str, callback_field: str, call: Call
) -> None:
    # the native side can complete a request before the call that issued it returns
    ffi.on_request = lambda req, resp: ffi.queue.put(_callback(callback_field))
    await asyncio.wait_for(call(_local_participant()), 1)


@pytest.mark.parametrize("name,callback_field,call", _CALLS[:3], ids=[c[0] for c in _CALLS[:3]])
async def test_cancelled_request_unsubscribes(
    ffi: SimpleNamespace, name: str, callback_field: str, call: Call
) -> None:
    task = asyncio.ensure_future(call(_local_participant()))
    await asyncio.sleep(0)
    assert len(ffi.queue._subscribers) == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not ffi.queue._subscribers


async def test_failing_request_unsubscribes(ffi: SimpleNamespace) -> None:
    def fail(req: proto_ffi.FfiRequest, resp: proto_ffi.FfiResponse) -> None:
        raise RuntimeError("native side refused")

    ffi.on_request = fail
    with pytest.raises(RuntimeError, match="native side refused"):
        await _local_participant().publish_data(b"x")
    assert not ffi.queue._subscribers


async def test_send_file_only_wakes_for_its_own_callback(ffi: SimpleNamespace) -> None:
    with tempfile.NamedTemporaryFile() as f:
        f.write(b"data")
        f.flush()
        task = asyncio.ensure_future(_local_participant().send_file(f.name, topic="t"))
        await asyncio.sleep(0)
        assert len(ffi.queue._subscribers) == 1
        loop = asyncio.get_running_loop()
        with patch.object(
            loop, "call_soon_threadsafe", wraps=loop.call_soon_threadsafe
        ) as schedule:
            for event in _other_events("send_file"):
                ffi.queue.put(event)
        assert schedule.call_count == 0
        ffi.queue.put(_callback("send_file"))
        await asyncio.wait_for(task, 1)


async def test_stream_writer_only_wakes_for_its_own_callback(ffi: SimpleNamespace) -> None:
    req = proto_ffi.FfiRequest()
    req.text_stream_write.writer_handle = 1
    task = asyncio.ensure_future(
        BaseStreamWriter._wait_for_callback(
            object(),
            req,
            "text_stream_writer_write",
            "text_stream_write",  # type: ignore[arg-type]
        )
    )
    await asyncio.sleep(0)
    assert len(ffi.queue._subscribers) == 1
    loop = asyncio.get_running_loop()
    with patch.object(loop, "call_soon_threadsafe", wraps=loop.call_soon_threadsafe) as schedule:
        for event in _other_events("text_stream_writer_write"):
            ffi.queue.put(event)
    assert schedule.call_count == 0
    ffi.queue.put(_callback("text_stream_writer_write"))
    await asyncio.wait_for(task, 1)


def _metadata_request() -> proto_ffi.FfiRequest:
    req = proto_ffi.FfiRequest()
    req.set_local_metadata.metadata = "m"
    return req


async def test_on_async_id_is_called_before_the_first_await(ffi: SimpleNamespace) -> None:
    from livekit.rtc._ffi_client import request_callback

    seen: list[int] = []
    req = proto_ffi.FfiRequest()
    req.set_local_metadata.metadata = "m"
    task = asyncio.ensure_future(
        request_callback(req, "set_local_metadata", on_async_id=seen.append)
    )
    # one scheduling step runs the coroutine up to its first suspension point
    await asyncio.sleep(0)
    assert seen == [ASYNC_ID]
    assert not task.done()

    ffi.queue.put(_callback("set_local_metadata"))
    assert (await asyncio.wait_for(task, 1)).set_local_metadata.async_id == ASYNC_ID


async def test_on_async_id_survives_cancellation_of_the_wait(ffi: SimpleNamespace) -> None:
    # A caller that is cancelled while waiting still has the id to find the callback later.
    from livekit.rtc._ffi_client import request_callback

    seen: list[int] = []
    req = proto_ffi.FfiRequest()
    req.set_local_metadata.metadata = "m"
    task = asyncio.ensure_future(
        request_callback(req, "set_local_metadata", on_async_id=seen.append)
    )
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert seen == [ASYNC_ID]
    assert not ffi.queue._subscribers


async def test_on_async_id_is_not_called_when_the_request_fails(ffi: SimpleNamespace) -> None:
    from livekit.rtc._ffi_client import request_callback

    def fail(req: proto_ffi.FfiRequest, resp: proto_ffi.FfiResponse) -> None:
        raise RuntimeError("native side refused")

    ffi.on_request = fail
    seen: list[int] = []
    with pytest.raises(RuntimeError, match="native side refused"):
        await request_callback(_metadata_request(), "set_local_metadata", on_async_id=seen.append)
    assert seen == []
    assert not ffi.queue._subscribers


async def test_failing_on_async_id_unsubscribes(ffi: SimpleNamespace) -> None:
    from livekit.rtc._ffi_client import request_callback

    def boom(async_id: int) -> None:
        raise ValueError("hook failed")

    with pytest.raises(ValueError, match="hook failed"):
        await request_callback(_metadata_request(), "set_local_metadata", on_async_id=boom)
    assert not ffi.queue._subscribers
