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

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from livekit import rtc
from livekit.rtc._proto import ffi_pb2 as proto_ffi
from livekit.rtc._proto import participant_pb2 as proto_participant
from livekit.rtc._proto import track_pb2 as proto_track


@pytest.fixture
def publication() -> rtc.RemoteTrackPublication:
    owned = proto_track.OwnedTrackPublication()
    owned.handle.id = 123
    owned.info.sid = "TR_test"
    owned.info.kind = rtc.TrackKind.KIND_AUDIO
    # No native handle exists in this unit test. Exercise the real constructor
    # without attempting to release a fake handle during garbage collection.
    with patch("livekit.rtc.track_publication.FfiHandle") as handle:
        handle.return_value.handle = owned.handle.id
        return rtc.RemoteTrackPublication(owned)


@pytest.mark.parametrize("enabled", [False, True])
def test_set_enabled_sends_publication_request(
    publication: rtc.RemoteTrackPublication, enabled: bool
) -> None:
    publication._subscribed = True

    with patch("livekit.rtc.track_publication.FfiClient") as ffi:
        publication.set_enabled(enabled)

    ffi.instance.request.assert_called_once()
    request = ffi.instance.request.call_args.args[0]
    assert request.WhichOneof("message") == "enable_remote_track_publication"
    assert request.enable_remote_track_publication.track_publication_handle == 123
    assert request.enable_remote_track_publication.enabled is enabled
    assert publication.enabled is enabled


def test_set_enabled_requires_subscription(publication: rtc.RemoteTrackPublication) -> None:
    assert not publication.enabled
    with patch("livekit.rtc.track_publication.FfiClient") as ffi:
        with pytest.raises(RuntimeError, match="unsubscribed track"):
            publication.set_enabled(False)
        ffi.instance.request.assert_not_called()


def test_failed_request_does_not_change_enabled(publication: rtc.RemoteTrackPublication) -> None:
    publication._subscribed = True
    assert publication.enabled
    with patch("livekit.rtc.track_publication.FfiClient") as ffi:
        ffi.instance.request.side_effect = RuntimeError("request failed")
        with pytest.raises(RuntimeError, match="request failed"):
            publication.set_enabled(False)
    assert publication.enabled


@pytest.mark.asyncio
async def test_room_eos_clears_remote_subscription(
    publication: rtc.RemoteTrackPublication,
) -> None:
    room = rtc.Room()
    owned = proto_participant.OwnedParticipant()
    owned.info.identity = "remote"
    with patch("livekit.rtc.participant.FfiHandle"):
        participant = rtc.RemoteParticipant(owned)
    participant._track_publications[publication.sid] = publication
    room._remote_participants[participant.identity] = participant
    publication._subscribed = True
    assert publication.enabled

    event = proto_ffi.FfiEvent()
    event.room_event.room_handle = 123
    event.room_event.eos.SetInParent()
    queue = MagicMock()
    queue.get = AsyncMock(return_value=event)

    # Simulate native shutdown without a preceding disconnected event.
    with (
        patch.object(room, "_ffi_handle", MagicMock(handle=123)),
        patch.object(room, "_ffi_queue", queue, create=True),
    ):
        await room._listen_task()

    assert not publication.subscribed
    assert not publication.enabled
