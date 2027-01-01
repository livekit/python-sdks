import asyncio
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from google.protobuf.duration_pb2 import Duration
from livekit import api


@pytest.mark.parametrize("operation", ["create", "transfer"])
@pytest.mark.parametrize(
    ("timeout", "expected"),
    [(None, 3.75), (3.5, 3.75), (4.0, 4.0)],
    ids=["default", "clamp", "longer"],
)
def test_fractional_ringing_timeout(operation, timeout, expected):
    async def run():
        response = MagicMock(status=200, read=AsyncMock(return_value=b""))
        session = MagicMock(spec=aiohttp.ClientSession)
        session.post.return_value.__aenter__.return_value = response
        sdk = api.LiveKitAPI.with_token("unused", "http://localhost:7880", session=session)
        ringing = Duration(seconds=1, nanos=750_000_000)

        if operation == "create":
            await sdk.sip.create_sip_participant(
                api.CreateSIPParticipantRequest(wait_until_answered=True, ringing_timeout=ringing),
                timeout=timeout,
            )
        else:
            await sdk.sip.transfer_sip_participant(
                api.TransferSIPParticipantRequest(ringing_timeout=ringing), timeout=timeout
            )

        session.post.assert_called_once()
        assert session.post.call_args.kwargs["timeout"].total == expected

    asyncio.run(run())


def test_create_sip_participant_copies_outbound_trunk_config():
    async def run():
        response = MagicMock(status=200, read=AsyncMock(return_value=b""))
        session = MagicMock(spec=aiohttp.ClientSession)
        session.post.return_value.__aenter__.return_value = response
        sdk = api.LiveKitAPI.with_token("unused", "http://localhost:7880", session=session)
        trunk_config = api.SIPOutboundConfig(
            hostname="sip.example.com",
            transport=api.SIPTransport.SIP_TRANSPORT_TLS,
            auth_username="user",
            auth_password="secret",
        )
        request = api.CreateSIPParticipantRequest(
            room_name="room",
            sip_call_to="+15551234567",
        )

        await sdk.sip.create_sip_participant(
            request,
            outbound_trunk_config=trunk_config,
        )

        session.post.assert_called_once()
        sent = api.CreateSIPParticipantRequest.FromString(session.post.call_args.kwargs["data"])
        assert sent.HasField("trunk")
        assert sent.trunk == trunk_config

    asyncio.run(run())


def test_create_sip_participant_replaces_existing_outbound_trunk_config():
    async def run():
        response = MagicMock(status=200, read=AsyncMock(return_value=b""))
        session = MagicMock(spec=aiohttp.ClientSession)
        session.post.return_value.__aenter__.return_value = response
        sdk = api.LiveKitAPI.with_token("unused", "http://localhost:7880", session=session)
        request = api.CreateSIPParticipantRequest(
            room_name="room",
            sip_call_to="+15551234567",
            trunk=api.SIPOutboundConfig(
                hostname="old.example.com",
                auth_username="stale",
            ),
        )
        replacement = api.SIPOutboundConfig(hostname="new.example.com")

        await sdk.sip.create_sip_participant(
            request,
            outbound_trunk_config=replacement,
        )

        session.post.assert_called_once()
        sent = api.CreateSIPParticipantRequest.FromString(session.post.call_args.kwargs["data"])
        assert sent.HasField("trunk")
        assert sent.trunk == replacement
        assert sent.trunk.auth_username == ""

    asyncio.run(run())


def test_create_sip_participant_copies_empty_outbound_trunk_config():
    async def run():
        response = MagicMock(status=200, read=AsyncMock(return_value=b""))
        session = MagicMock(spec=aiohttp.ClientSession)
        session.post.return_value.__aenter__.return_value = response
        sdk = api.LiveKitAPI.with_token("unused", "http://localhost:7880", session=session)
        request = api.CreateSIPParticipantRequest(
            room_name="room",
            sip_call_to="+15551234567",
        )

        await sdk.sip.create_sip_participant(
            request,
            outbound_trunk_config=api.SIPOutboundConfig(),
        )

        session.post.assert_called_once()
        sent = api.CreateSIPParticipantRequest.FromString(session.post.call_args.kwargs["data"])
        assert sent.HasField("trunk")
        assert sent.trunk == api.SIPOutboundConfig()

    asyncio.run(run())


def test_create_sip_participant_preserves_trunk_when_outbound_trunk_config_is_none():
    async def run():
        response = MagicMock(status=200, read=AsyncMock(return_value=b""))
        session = MagicMock(spec=aiohttp.ClientSession)
        session.post.return_value.__aenter__.return_value = response
        sdk = api.LiveKitAPI.with_token("unused", "http://localhost:7880", session=session)

        existing_trunk = api.SIPOutboundConfig(hostname="existing.example.com")
        await sdk.sip.create_sip_participant(
            api.CreateSIPParticipantRequest(
                room_name="room",
                sip_call_to="+15551234567",
                trunk=existing_trunk,
            ),
            outbound_trunk_config=None,
        )
        sent_with_trunk = api.CreateSIPParticipantRequest.FromString(
            session.post.call_args.kwargs["data"]
        )
        assert sent_with_trunk.HasField("trunk")
        assert sent_with_trunk.trunk == existing_trunk

        session.post.reset_mock()
        await sdk.sip.create_sip_participant(
            api.CreateSIPParticipantRequest(
                room_name="room",
                sip_call_to="+15551234567",
            ),
            outbound_trunk_config=None,
        )
        session.post.assert_called_once()
        sent_without_trunk = api.CreateSIPParticipantRequest.FromString(
            session.post.call_args.kwargs["data"]
        )
        assert not sent_without_trunk.HasField("trunk")

    asyncio.run(run())
