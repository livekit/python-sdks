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

import pytest

from livekit import rtc
from livekit.rtc import _ffi_client
from livekit.rtc._ffi_client import INVALID_HANDLE
from livekit.rtc._proto import ffi_pb2 as proto_ffi
from livekit.rtc._proto import handle_pb2 as proto_handle
from livekit.rtc._proto import track_pb2 as proto_track


def _remote_publication(kind: proto_track.TrackKind.ValueType) -> rtc.RemoteTrackPublication:
    return rtc.RemoteTrackPublication(
        proto_track.OwnedTrackPublication(
            handle=proto_handle.FfiOwnedHandle(id=INVALID_HANDLE),
            info=proto_track.TrackPublicationInfo(sid="TR_TEST", kind=kind),
        )
    )


class _MockFfiClient:
    def __init__(self) -> None:
        self.requests: list[proto_ffi.FfiRequest] = []

    def request(self, req: proto_ffi.FfiRequest) -> proto_ffi.FfiResponse:
        self.requests.append(req)
        return proto_ffi.FfiResponse()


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
