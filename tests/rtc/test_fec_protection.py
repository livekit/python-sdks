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

import os
import uuid

import pytest

from livekit import api, rtc
from livekit.rtc import _ffi_client
from livekit.rtc._ffi_client import INVALID_HANDLE
from livekit.rtc._proto import ffi_pb2 as proto_ffi
from livekit.rtc._proto import handle_pb2 as proto_handle
from livekit.rtc._proto import track_pb2 as proto_track


def _local_publication(kind: proto_track.TrackKind.ValueType) -> rtc.LocalTrackPublication:
    return rtc.LocalTrackPublication(
        proto_track.OwnedTrackPublication(
            handle=proto_handle.FfiOwnedHandle(id=INVALID_HANDLE),
            info=proto_track.TrackPublicationInfo(sid="TR_LOCAL", kind=kind),
        )
    )


def _remote_publication(kind: proto_track.TrackKind.ValueType) -> rtc.RemoteTrackPublication:
    return rtc.RemoteTrackPublication(
        proto_track.OwnedTrackPublication(
            handle=proto_handle.FfiOwnedHandle(id=INVALID_HANDLE),
            info=proto_track.TrackPublicationInfo(sid="TR_TEST", kind=kind),
        )
    )


class _MockFfiClient:
    def __init__(self, response: proto_ffi.FfiResponse | None = None) -> None:
        self.requests: list[proto_ffi.FfiRequest] = []
        self._response = response or proto_ffi.FfiResponse()

    def request(self, req: proto_ffi.FfiRequest) -> proto_ffi.FfiResponse:
        self.requests.append(req)
        return self._response


class _StopConnect(Exception):
    pass


class _MockQueue:
    def subscribe(self, *args: object, **kwargs: object) -> object:
        return object()

    def unsubscribe(self, queue: object) -> None:
        pass


class _ConnectCapturingFfiClient:
    """Captures the connect request, then aborts the connection attempt."""

    def __init__(self) -> None:
        self.queue = _MockQueue()
        self.requests: list[proto_ffi.FfiRequest] = []

    def request(self, req: proto_ffi.FfiRequest) -> proto_ffi.FfiResponse:
        self.requests.append(req)
        raise _StopConnect


@pytest.mark.parametrize(
    ("mode", "level"),
    [
        (rtc.FecProtectionMode.FEC_MODE_DISABLED, None),
        (rtc.FecProtectionMode.FEC_MODE_ADAPTIVE, None),
        (rtc.FecProtectionMode.FEC_MODE_FIXED, rtc.FecProtectionLevel.FEC_LEVEL_HIGH),
        (rtc.FecProtectionMode.FEC_MODE_MINIMUM, rtc.FecProtectionLevel.FEC_LEVEL_LOW),
    ],
)
def test_set_fec_protection_sends_request(
    monkeypatch: pytest.MonkeyPatch,
    mode: rtc.FecProtectionMode.ValueType,
    level: rtc.FecProtectionLevel.ValueType | None,
) -> None:
    client = _MockFfiClient()
    monkeypatch.setattr(_ffi_client.FfiClient, "_instance", client)
    publication = _remote_publication(proto_track.TrackKind.KIND_VIDEO)

    protection = rtc.FecProtection(mode=mode)
    if level is not None:
        protection.level = level
    publication.set_fec_protection(protection)

    assert len(client.requests) == 1
    req = client.requests[0].set_remote_track_publication_fec_protection
    assert req.track_publication_handle == INVALID_HANDLE
    assert req.protection == protection


def test_set_fec_protection_rejects_audio(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _MockFfiClient()
    monkeypatch.setattr(_ffi_client.FfiClient, "_instance", client)
    publication = _remote_publication(proto_track.TrackKind.KIND_AUDIO)

    with pytest.raises(ValueError):
        publication.set_fec_protection(
            rtc.FecProtection(mode=rtc.FecProtectionMode.FEC_MODE_ADAPTIVE)
        )
    assert client.requests == []


def test_publish_options_carry_fec() -> None:
    options = rtc.TrackPublishOptions(
        simulcast=False,
        fec=rtc.FecProtection(
            mode=rtc.FecProtectionMode.FEC_MODE_FIXED,
            level=rtc.FecProtectionLevel.FEC_LEVEL_MEDIUM,
        ),
    )
    assert options.HasField("fec")
    assert options.fec.level == rtc.FecProtectionLevel.FEC_LEVEL_MEDIUM


def test_room_options_enable_flex_fec_by_default() -> None:
    assert rtc.RoomOptions().flex_fec is True


@pytest.mark.asyncio
@pytest.mark.parametrize("flex_fec", [True, False])
async def test_connect_forwards_flex_fec(monkeypatch: pytest.MonkeyPatch, flex_fec: bool) -> None:
    client = _ConnectCapturingFfiClient()
    monkeypatch.setattr(_ffi_client.FfiClient, "_instance", client)
    room = rtc.Room()

    with pytest.raises(_StopConnect):
        await room.connect("ws://localhost:7880", "token", rtc.RoomOptions(flex_fec=flex_fec))

    assert len(client.requests) == 1
    options = client.requests[0].connect.options
    assert options.HasField("flex_fec")
    assert options.flex_fec is flex_fec


# LocalTrackPublication creates an asyncio.Future, so these tests run inside an event loop.
@pytest.mark.parametrize(
    ("mode", "level"),
    [
        (rtc.FecProtectionMode.FEC_MODE_DISABLED, None),
        (rtc.FecProtectionMode.FEC_MODE_ADAPTIVE, None),
        (rtc.FecProtectionMode.FEC_MODE_FIXED, rtc.FecProtectionLevel.FEC_LEVEL_HIGH),
        (rtc.FecProtectionMode.FEC_MODE_MINIMUM, rtc.FecProtectionLevel.FEC_LEVEL_LOW),
    ],
)
async def test_local_set_fec_protection_sends_request(
    monkeypatch: pytest.MonkeyPatch,
    mode: rtc.FecProtectionMode.ValueType,
    level: rtc.FecProtectionLevel.ValueType | None,
) -> None:
    client = _MockFfiClient()
    monkeypatch.setattr(_ffi_client.FfiClient, "_instance", client)
    publication = _local_publication(proto_track.TrackKind.KIND_VIDEO)

    protection = rtc.FecProtection(mode=mode)
    if level is not None:
        protection.level = level
    publication.set_fec_protection(protection)

    assert len(client.requests) == 1
    req = client.requests[0].set_local_track_publication_fec_protection
    assert req.track_publication_handle == INVALID_HANDLE
    assert req.protection == protection


async def test_local_set_fec_protection_raises_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    response = proto_ffi.FfiResponse()
    response.set_local_track_publication_fec_protection.error = "set_parameters failed"
    client = _MockFfiClient(response)
    monkeypatch.setattr(_ffi_client.FfiClient, "_instance", client)
    publication = _local_publication(proto_track.TrackKind.KIND_VIDEO)

    with pytest.raises(RuntimeError, match="set_parameters failed"):
        publication.set_fec_protection(
            rtc.FecProtection(mode=rtc.FecProtectionMode.FEC_MODE_DISABLED)
        )


async def test_local_set_fec_protection_rejects_audio(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _MockFfiClient()
    monkeypatch.setattr(_ffi_client.FfiClient, "_instance", client)
    publication = _local_publication(proto_track.TrackKind.KIND_AUDIO)

    with pytest.raises(ValueError):
        publication.set_fec_protection(
            rtc.FecProtection(mode=rtc.FecProtectionMode.FEC_MODE_ADAPTIVE)
        )
    assert client.requests == []


def _native_lib_missing() -> bool:
    try:
        _ffi_client.get_ffi_lib()
    except Exception:
        return True
    return False


def _credentials_missing() -> bool:
    return not all(os.getenv(v) for v in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"))


skip_without_native_lib = pytest.mark.skipif(
    _native_lib_missing(),
    reason="native livekit-ffi library not found (set LIVEKIT_LIB_PATH to run)",
)
skip_without_credentials = pytest.mark.skipif(
    _credentials_missing(),
    reason="LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET are required",
)


# Smoke tests against the real native library: no mock client, no server.
# The FFI answers a request it cannot decode, or whose handler fails (here: an
# unknown track handle), with an invalid handle, which the client reports as
# RuntimeError. This cannot tell the two causes apart; it checks that the native
# library knows the request. A library that silently ignored it would return a
# valid empty response, and the setter would not raise at all.
@pytest.mark.parametrize(
    ("mode", "level"),
    [
        (rtc.FecProtectionMode.FEC_MODE_DISABLED, None),
        (rtc.FecProtectionMode.FEC_MODE_ADAPTIVE, None),
        (rtc.FecProtectionMode.FEC_MODE_FIXED, rtc.FecProtectionLevel.FEC_LEVEL_HIGH),
        (rtc.FecProtectionMode.FEC_MODE_MINIMUM, rtc.FecProtectionLevel.FEC_LEVEL_LOW),
    ],
)
@skip_without_native_lib
async def test_native_local_set_fec_protection_is_decoded(
    mode: rtc.FecProtectionMode.ValueType,
    level: rtc.FecProtectionLevel.ValueType | None,
) -> None:
    publication = _local_publication(proto_track.TrackKind.KIND_VIDEO)

    protection = rtc.FecProtection(mode=mode)
    if level is not None:
        protection.level = level
    with pytest.raises(RuntimeError, match="FFI request failed: set_local_track_publication"):
        publication.set_fec_protection(protection)


@pytest.mark.asyncio
@pytest.mark.parametrize("flex_fec", [True, False])
@skip_without_native_lib
@skip_without_credentials
async def test_native_connect_accepts_flex_fec(flex_fec: bool) -> None:
    url = os.environ["LIVEKIT_URL"]
    room_name = f"fec-flex-{uuid.uuid4().hex[:8]}"
    token = (
        api.AccessToken()
        .with_identity("fec-test")
        .with_name("fec-test")
        .with_grants(api.VideoGrants(room_join=True, room=room_name))
        .to_jwt()
    )

    room = rtc.Room()
    await room.connect(url, token, rtc.RoomOptions(flex_fec=flex_fec))
    try:
        assert room.isconnected()
    finally:
        await room.disconnect()
