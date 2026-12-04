import asyncio
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from google.protobuf.duration_pb2 import Duration

from livekit import api
from livekit.api._dial_timeout import dial_timeout


@pytest.mark.parametrize("operation", ["create", "transfer"])
@pytest.mark.parametrize(
    ("duration", "timeout", "wire_duration", "http_timeout"),
    [
        (None, None, Duration(seconds=30), 32),
        (Duration(), 1, Duration(seconds=30), 32),
        (Duration(), 40, Duration(seconds=30), 40),
        (Duration(nanos=-1), None, Duration(seconds=30), 32),
        (Duration(seconds=-3, nanos=-5), None, Duration(seconds=30), 32),
        (Duration(seconds=7), None, Duration(seconds=7), 9),
        (Duration(nanos=1), 5, Duration(nanos=1), 5),
    ],
    ids=["unset", "zero-short", "zero-long", "negative-nanos", "negative", "positive", "subsecond"],
)
def test_default_ringing_window_on_wire(operation, duration, timeout, wire_duration, http_timeout):
    async def run():
        session = MagicMock(spec=aiohttp.ClientSession)
        session.post.return_value.__aenter__.return_value = MagicMock(
            status=200, read=AsyncMock(return_value=b"")
        )
        sdk = api.LiveKitAPI.with_token("unused", "http://localhost:7880", session=session)
        if operation == "create":
            request = api.CreateSIPParticipantRequest(wait_until_answered=True)
            call = sdk.sip.create_sip_participant
        else:
            request = api.TransferSIPParticipantRequest()
            call = sdk.sip.transfer_sip_participant
        if duration is not None:
            request.ringing_timeout.CopyFrom(duration)

        await call(request, timeout=timeout)

        session.post.assert_called_once()
        posted = session.post.call_args.kwargs
        assert type(request).FromString(posted["data"]).ringing_timeout == wire_duration
        assert posted["timeout"].total == http_timeout

    asyncio.run(run())


@pytest.mark.parametrize("duration", [Duration(), Duration(nanos=-1)])
def test_unpinned_timeout_uses_default_without_changing_request(duration):
    request = api.TransferSIPParticipantRequest(ringing_timeout=duration)
    assert dial_timeout(None, request) == 32
    assert request.ringing_timeout == duration
