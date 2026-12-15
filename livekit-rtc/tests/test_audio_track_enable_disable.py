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

"""Server-backed audio subscription toggle test."""

import asyncio
import contextlib
import math
import os
from array import array
from typing import AsyncIterator, Tuple

import pytest

from livekit import rtc

from utils import (  # type: ignore[import-not-found]
    create_token,
    ensure_track_subscribed,
    expect_room_event,
    skip_if_no_credentials,
    unique_room_name,
)


async def _received_packets(track: rtc.Track) -> int:
    stats = await asyncio.wait_for(track.get_stats(), timeout=10.0)
    return sum(
        stat.inbound_rtp.received.packets_received
        for stat in stats
        if stat.WhichOneof("stats") == "inbound_rtp"
    )


@contextlib.asynccontextmanager
async def _subscribed_audio(
    room_base: str,
) -> AsyncIterator[Tuple[rtc.Room, rtc.LocalTrackPublication, rtc.RemoteTrackPublication]]:
    """Publishes a tone from one room and yields once another room has subscribed to it."""
    room_name = unique_room_name(room_base)
    url = os.environ["LIVEKIT_URL"]
    sender, receiver = rtc.Room(), rtc.Room()
    source = rtc.AudioSource(48000, 1)
    frame = rtc.AudioFrame(
        array("h", (int(8000 * math.sin(2 * math.pi * i / 48)) for i in range(480))).tobytes(),
        sample_rate=48000,
        num_channels=1,
        samples_per_channel=480,
    )

    async def publish_audio() -> None:
        while True:
            await source.capture_frame(frame)
            await asyncio.sleep(0.01)

    task = None
    try:
        await sender.connect(url, create_token("sender", room_name))
        await receiver.connect(url, create_token("receiver", room_name))
        local_track = rtc.LocalAudioTrack.create_audio_track("tone", source)
        local_pub = await sender.local_participant.publish_track(
            local_track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        )
        task = asyncio.create_task(publish_audio())
        publication = await ensure_track_subscribed(receiver, local_pub.sid)
        yield receiver, local_pub, publication
    finally:
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await receiver.disconnect()
        await sender.disconnect()
        await source.aclose()


@skip_if_no_credentials()  # type: ignore[untyped-decorator]
@pytest.mark.asyncio
async def test_audio_track_enable_disable() -> None:
    async with _subscribed_audio("audio-track-toggle") as (receiver, local_pub, publication):
        track = publication.track
        assert track is not None
        assert publication.enabled

        # Observe real inbound RTP, rather than relying on local mute state or
        # AudioStream callbacks (which may contain synthesized silence).
        async def wait_for_packets(start: int) -> None:
            deadline = asyncio.get_running_loop().time() + 20.0
            while asyncio.get_running_loop().time() < deadline:
                if await _received_packets(track) > start + 10:
                    return
                await asyncio.sleep(0.2)
            raise AssertionError("Incoming RTP did not resume")

        await wait_for_packets(await _received_packets(track))
        unsubscribed = expect_room_event(
            receiver, "track_unsubscribed", lambda _track, pub, _p: pub.sid == publication.sid
        )
        publication.set_enabled(False)
        assert not publication.enabled
        # Give signaling and already queued RTP time to drain.
        await asyncio.sleep(3.0)
        paused = await _received_packets(track)
        await asyncio.sleep(2.0)
        assert await _received_packets(track) - paused <= 2
        assert publication.subscribed
        assert publication.track is track
        assert not unsubscribed.done()

        publication.set_enabled(True)
        assert publication.enabled
        await wait_for_packets(await _received_packets(track))
        assert publication.track is track
        assert not unsubscribed.done()
        assert not local_pub.muted


# Against a local `livekit-server --dev` this passes, but against the server CI uses
# the re-subscription usually never arrives. Non-strict, so it keeps running and an
# unexpected pass shows up as XPASS. Remove the marker once #996 is resolved.
@pytest.mark.xfail(
    reason="set_subscribed(True) after set_subscribed(False) does not re-subscribe "
    "against the CI server (#996)",
    strict=False,
)
@skip_if_no_credentials()  # type: ignore[untyped-decorator]
@pytest.mark.asyncio
async def test_audio_track_resubscribe_resets_enabled() -> None:
    async with _subscribed_audio("audio-track-resubscribe") as (receiver, local_pub, publication):
        unsubscribed = expect_room_event(
            receiver, "track_unsubscribed", lambda _track, pub, _p: pub.sid == publication.sid
        )

        # A genuinely new subscription resets the locally observable state.
        publication.set_enabled(False)
        publication.set_subscribed(False)
        await asyncio.wait_for(unsubscribed, timeout=20.0)
        assert not publication.enabled
        publication.set_subscribed(True)
        resubscribed = await ensure_track_subscribed(receiver, local_pub.sid)
        assert resubscribed.enabled
