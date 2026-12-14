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

"""Room.connect cancellation: a connection that lands afterwards must be torn down.

The FFI connect request cannot be aborted once it is sent. When the caller stops
waiting (``asyncio.wait_for``, a cancelled job, ...) the native session still
completes, and the SDK has to dispose of it instead of leaving it running. Until
it does, the abandoned session keeps the same identity, which makes the next join
with that token get disconnected, and it holds the FFI's room-event handshake open.

The FFI also hands the client handles for the room, its participants and their
publications: those are owned by the client and have to be dropped with the room.
"""

from __future__ import annotations

import asyncio
import ctypes
import os
from types import SimpleNamespace
from typing import Callable, Iterator

import pytest
from google.protobuf.descriptor import Descriptor, FieldDescriptor
from google.protobuf.message import Message

from livekit import rtc
from livekit.rtc._ffi_client import FfiClient, FfiQueue
from livekit.rtc._proto import ffi_pb2 as proto_ffi
from livekit.rtc._proto import room_pb2 as proto_room
from livekit.rtc.room import _owned_handles


class FakeFfiLib:
    """Records the handles the SDK asks the native library to drop."""

    def __init__(self) -> None:
        self.dropped: list[int] = []

    def livekit_ffi_drop_handle(self, handle: ctypes.c_uint64) -> bool:
        self.dropped.append(handle.value)
        return True


class FakeFfi:
    """FFI stand-in whose connect callback the test releases when it chooses."""

    def __init__(self) -> None:
        self.queue = FfiQueue[proto_ffi.FfiEvent]()
        self.lib = FakeFfiLib()
        self.requests: list[proto_ffi.FfiRequest] = []
        self.room_events_on_disconnect: list[proto_ffi.FfiEvent] = []
        self._next_async_id = 0

    @property
    def methods(self) -> list[str]:
        return [req.WhichOneof("message") or "" for req in self.requests]

    def request(self, req: proto_ffi.FfiRequest) -> proto_ffi.FfiResponse:
        which = req.WhichOneof("message")
        self.requests.append(req)

        response = proto_ffi.FfiResponse()
        if which == "connect":
            self._next_async_id += 1
            response.connect.async_id = self._next_async_id
        elif which == "ready_for_room_event":
            pass
        elif which == "disconnect":
            self._next_async_id += 1
            response.disconnect.async_id = self._next_async_id
            # Events the room forwarded before the FFI answered the disconnect.
            for event in self.room_events_on_disconnect:
                self.queue.put(event)
            event = proto_ffi.FfiEvent()
            event.disconnect.async_id = response.disconnect.async_id
            self.queue.put(event)
            eos = proto_ffi.FfiEvent()
            eos.room_event.room_handle = req.disconnect.room_handle
            eos.room_event.eos.SetInParent()
            self.queue.put(eos)
        else:
            raise AssertionError(f"unexpected FFI request: {which}")
        return response

    def deliver_connect(
        self, *, async_id: int = 1, handle: int = 7, sid: str = "RM_late", error: str = ""
    ) -> None:
        event = proto_ffi.FfiEvent()
        event.connect.async_id = async_id
        if error:
            event.connect.error = error
        else:
            result = event.connect.result
            result.room.handle.id = handle
            result.room.info.sid = sid
            result.local_participant.handle.id = handle + 1
            participant = result.participants.add()
            participant.participant.handle.id = handle + 2
            publication = participant.publications.add()
            publication.handle.id = handle + 3
        self.queue.put(event)


@pytest.fixture
def fake_ffi(monkeypatch: pytest.MonkeyPatch) -> FakeFfi:
    fake = FakeFfi()
    # The handle wrapper drops natively only for the process that owns the runtime,
    # so it has to see this PID to hand the drops to the fake library.
    monkeypatch.setattr(
        FfiClient,
        "_instance",
        SimpleNamespace(
            queue=fake.queue, request=fake.request, _pid=os.getpid(), _ffi_lib=fake.lib
        ),
    )
    return fake


def track_published_event(handle: int, room_handle: int) -> proto_ffi.FfiEvent:
    event = proto_ffi.FfiEvent()
    event.room_event.room_handle = room_handle
    event.room_event.track_published.participant_identity = "remote"
    event.room_event.track_published.publication.handle.id = handle
    return event


def participant_connected_event(handle: int, room_handle: int) -> proto_ffi.FfiEvent:
    event = proto_ffi.FfiEvent()
    event.room_event.room_handle = room_handle
    event.room_event.participant_connected.info.handle.id = handle
    return event


def text_stream_opened_event(handle: int, room_handle: int) -> proto_ffi.FfiEvent:
    event = proto_ffi.FfiEvent()
    event.room_event.room_handle = room_handle
    event.room_event.text_stream_opened.reader.handle.id = handle
    return event


def byte_stream_opened_event(handle: int, room_handle: int) -> proto_ffi.FfiEvent:
    event = proto_ffi.FfiEvent()
    event.room_event.room_handle = room_handle
    event.room_event.byte_stream_opened.reader.handle.id = handle
    return event


def data_track_published_event(handle: int, room_handle: int) -> proto_ffi.FfiEvent:
    event = proto_ffi.FfiEvent()
    event.room_event.room_handle = room_handle
    event.room_event.data_track_published.track.handle.id = handle
    return event


async def wait_until(predicate: Callable[[], bool], timeout: float = 1.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition was not met before the timeout")
        await asyncio.sleep(0)


async def start_connect(room: rtc.Room, fake_ffi: FakeFfi) -> asyncio.Task[None]:
    task = asyncio.create_task(room.connect("wss://example.invalid", "token"))
    await wait_until(lambda: fake_ffi.methods == ["connect"])
    return task


async def test_cancelled_connect_disconnects_and_releases_the_room(fake_ffi: FakeFfi) -> None:
    room = rtc.Room()
    task = await start_connect(room, fake_ffi)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not room.isconnected()
    assert fake_ffi.methods == ["connect"]

    # The native attempt completes after the caller has given up, and the room
    # forwards events before the disconnect is answered. A second room's events
    # must not be touched.
    fake_ffi.room_events_on_disconnect = [
        track_published_event(handle=11, room_handle=7),
        text_stream_opened_event(handle=12, room_handle=7),
        byte_stream_opened_event(handle=13, room_handle=7),
        data_track_published_event(handle=14, room_handle=7),
        participant_connected_event(handle=20, room_handle=99),
        text_stream_opened_event(handle=21, room_handle=99),
    ]
    fake_ffi.deliver_connect()
    await wait_until(lambda: "disconnect" in fake_ffi.methods)

    # The SDK answers the handshake and disconnects the room it just received.
    assert fake_ffi.methods == ["connect", "ready_for_room_event", "disconnect"]
    assert fake_ffi.requests[1].ready_for_room_event.room_handle == 7
    assert fake_ffi.requests[2].disconnect.room_handle == 7

    # The room handle, the handles from the connect result (local participant,
    # remote participant, its publication) and the handles carried by the events
    # (publication, text and byte stream readers, data track) are all owned by the
    # client and must be dropped. The other room's handles are not.
    await wait_until(lambda: not fake_ffi.queue._subscribers)
    assert sorted(fake_ffi.lib.dropped) == [7, 8, 9, 10, 11, 12, 13, 14]


async def test_cancelled_connect_that_fails_natively_only_unsubscribes(fake_ffi: FakeFfi) -> None:
    room = rtc.Room()
    task = await start_connect(room, fake_ffi)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    fake_ffi.deliver_connect(error="connection failed")
    await wait_until(lambda: not fake_ffi.queue._subscribers)

    # Nothing was connected, so there is no room to disconnect and nothing to drop.
    assert fake_ffi.methods == ["connect"]
    assert fake_ffi.lib.dropped == []


async def test_failed_connect_still_raises_and_unsubscribes(fake_ffi: FakeFfi) -> None:
    room = rtc.Room()
    task = await start_connect(room, fake_ffi)

    fake_ffi.deliver_connect(error="invalid token")
    with pytest.raises(rtc.ConnectError):
        await task

    assert fake_ffi.methods == ["connect"]
    assert not fake_ffi.queue._subscribers
    assert fake_ffi.lib.dropped == []


async def test_connect_after_a_cancelled_connect_keeps_using_the_new_subscription(
    fake_ffi: FakeFfi,
) -> None:
    room = rtc.Room()
    first = await start_connect(room, fake_ffi)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first

    # The late connection of the first attempt lands while the second attempt is
    # waiting. Its cleanup must not touch the subscription the second attempt uses.
    second = asyncio.create_task(room.connect("wss://example.invalid", "token"))
    await wait_until(lambda: fake_ffi.methods == ["connect", "connect"])
    fake_ffi.deliver_connect()
    await wait_until(lambda: "disconnect" in fake_ffi.methods)

    fake_ffi.deliver_connect(async_id=2, handle=20, sid="RM_second")
    await asyncio.wait_for(second, 1)
    assert room.isconnected()
    assert await room.sid == "RM_second"

    await asyncio.wait_for(room.disconnect(), 1)


def _owned_handle_paths(
    descriptor: Descriptor, path: tuple[FieldDescriptor, ...] = ()
) -> Iterator[tuple[FieldDescriptor, ...]]:
    """Paths from ``descriptor`` to every ``FfiOwnedHandle`` it can carry."""
    for field in descriptor.fields:
        if field.message_type is None or field in path:
            continue
        if field.message_type.full_name == "livekit.proto.FfiOwnedHandle":
            yield path + (field,)
        else:
            yield from _owned_handle_paths(field.message_type, path + (field,))


def _set_handle(
    event: proto_room.RoomEvent, path: tuple[FieldDescriptor, ...], handle: int
) -> None:
    message: Message = event
    for field in path:
        child = getattr(message, field.name)
        # A repeated message field is a container: hand over one element.
        message = child.add() if hasattr(child, "add") else child
    message.id = handle  # type: ignore[attr-defined]


ROOM_EVENT_HANDLE_PATHS = list(_owned_handle_paths(proto_room.RoomEvent.DESCRIPTOR))


def test_room_event_handle_paths_are_found() -> None:
    # Guards the walk below: these kinds are known to carry handles.
    kinds = {path[0].name for path in ROOM_EVENT_HANDLE_PATHS}
    assert {"participant_connected", "track_published", "track_subscribed"} <= kinds


@pytest.mark.parametrize("path", ROOM_EVENT_HANDLE_PATHS, ids=lambda p: ".".join(f.name for f in p))
def test_owned_handles_covers_every_room_event_handle(
    fake_ffi: FakeFfi, path: tuple[FieldDescriptor, ...]
) -> None:
    # Every handle a room event can hand over must be dropped when a cancelled
    # connection is torn down, including kinds added to room.proto later.
    event = proto_ffi.FfiEvent()
    event.room_event.room_handle = 7
    _set_handle(event.room_event, path, 42)

    handles = _owned_handles(event, room_handle=7)
    assert [h.handle for h in handles] == [42]
    for h in handles:
        h.dispose()
    assert fake_ffi.lib.dropped == [42]
