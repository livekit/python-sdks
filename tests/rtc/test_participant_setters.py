from __future__ import annotations

import os
from typing import Awaitable, Callable

import pytest

from livekit import rtc
from livekit.rtc import _ffi_client
from livekit.rtc._proto import ffi_pb2 as proto_ffi
from livekit.rtc._proto import handle_pb2 as proto_handle
from livekit.rtc._proto import participant_pb2 as proto_participant
from livekit.rtc.participant import LocalParticipant, ParticipantError


def _create_local_participant() -> LocalParticipant:
    room = rtc.Room()
    return LocalParticipant(
        room._room_queue,
        proto_participant.OwnedParticipant(
            handle=proto_handle.FfiOwnedHandle(id=0),
            info=proto_participant.ParticipantInfo(sid="PA_TEST", identity="tester"),
        ),
    )


class _MockFfiClient:
    """Answers each request with a callback for its async_id, carrying `error`."""

    def __init__(self, field: str, error: str | None) -> None:
        self.queue: _ffi_client.FfiQueue[proto_ffi.FfiEvent] = _ffi_client.FfiQueue()
        self._pid = os.getpid()
        self._field = field
        self._error = error

    def request(self, req: proto_ffi.FfiRequest) -> proto_ffi.FfiResponse:
        assert req.WhichOneof("message") == self._field
        resp = proto_ffi.FfiResponse()
        getattr(resp, self._field).async_id = 7

        ev = proto_ffi.FfiEvent()
        cb = getattr(ev, self._field)
        cb.async_id = 7
        if self._error is not None:
            cb.error = self._error
        self.queue.put(ev)
        return resp


_SETTERS: list[tuple[str, Callable[[LocalParticipant], Awaitable[None]]]] = [
    ("set_local_metadata", lambda lp: lp.set_metadata("meta")),
    ("set_local_name", lambda lp: lp.set_name("name")),
    ("set_local_attributes", lambda lp: lp.set_attributes({"k": "v"})),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("field,call", _SETTERS, ids=[f for f, _ in _SETTERS])
async def test_setter_raises_on_error(
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    call: Callable[[LocalParticipant], Awaitable[None]],
) -> None:
    monkeypatch.setattr(
        _ffi_client.FfiClient, "_instance", _MockFfiClient(field, "insufficient permissions")
    )
    lp = _create_local_participant()

    with pytest.raises(ParticipantError) as exc_info:
        await call(lp)
    assert exc_info.value.message == "insufficient permissions"


@pytest.mark.asyncio
@pytest.mark.parametrize("field,call", _SETTERS, ids=[f for f, _ in _SETTERS])
async def test_setter_succeeds_without_error(
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    call: Callable[[LocalParticipant], Awaitable[None]],
) -> None:
    monkeypatch.setattr(_ffi_client.FfiClient, "_instance", _MockFfiClient(field, None))
    lp = _create_local_participant()

    await call(lp)
