import calendar
import datetime
import json

import jwt
import pytest
from livekit.api import (
    AccessToken,
    AgentDatabaseGrants,
    AgentEndpointGrants,
    AgentGrants,
    AgentThreadGrants,
    InferenceGrants,
    ObservabilityGrants,
    SIPGrants,
    TokenVerifier,
    VideoGrants,
)
from livekit.protocol.room import RoomConfiguration
from livekit.protocol.agent_dispatch import RoomAgentDispatch

TEST_API_KEY = "myapikey"
TEST_API_SECRET = "thiskeyistotallyunsafe-but-32-bytes-long"


def test_verify_token() -> None:
    grants = VideoGrants(room_join=True, room="test_room")
    sip = SIPGrants(admin=True)

    token = (
        AccessToken(TEST_API_KEY, TEST_API_SECRET)
        .with_identity("test_identity")
        .with_metadata("test_metadata")
        .with_grants(grants)
        .with_sip_grants(sip)
        .with_attributes({"key1": "value1", "key2": "value2"})
        .to_jwt()
    )

    token_verifier = TokenVerifier(TEST_API_KEY, TEST_API_SECRET)
    claims = token_verifier.verify(token)

    assert claims.identity == "test_identity"
    assert claims.metadata == "test_metadata"
    assert claims.video == grants
    assert claims.sip == sip
    assert claims.attributes is not None
    assert claims.attributes["key1"] == "value1"
    assert claims.attributes["key2"] == "value2"


def test_verify_token_preserves_can_subscribe_metrics() -> None:
    # minted the way other server SDKs do, with the canSubscribeMetrics video grant
    now = calendar.timegm(datetime.datetime.now(datetime.timezone.utc).utctimetuple())
    token = jwt.encode(
        {
            "iss": TEST_API_KEY,
            "sub": "test_identity",
            "nbf": now,
            "exp": now + 3600,
            "video": {"roomJoin": True, "room": "test_room", "canSubscribeMetrics": True},
        },
        TEST_API_SECRET,
        algorithm="HS256",
    )

    claims = TokenVerifier(TEST_API_KEY, TEST_API_SECRET).verify(token)
    assert claims.video is not None
    assert claims.video.can_subscribe_metrics is True


def test_mint_token_with_can_subscribe_metrics() -> None:
    grants = VideoGrants(room_join=True, room="test_room", can_subscribe_metrics=True)
    token = (
        AccessToken(TEST_API_KEY, TEST_API_SECRET)
        .with_identity("test_identity")
        .with_grants(grants)
        .to_jwt()
    )

    payload = jwt.decode(token, options={"verify_signature": False})
    assert payload["video"]["canSubscribeMetrics"] is True
    assert TokenVerifier(TEST_API_KEY, TEST_API_SECRET).verify(token).video == grants


def test_mint_token_with_can_receive_sensitive_data() -> None:
    grants = VideoGrants(
        room_join=True, room="test_room", can_receive_sensitive_data=["call_input"]
    )
    token = (
        AccessToken(TEST_API_KEY, TEST_API_SECRET)
        .with_identity("test_identity")
        .with_grants(grants)
        .to_jwt()
    )

    payload = jwt.decode(token, options={"verify_signature": False})
    assert payload["video"]["canReceiveSensitiveData"] == ["call_input"]
    assert TokenVerifier(TEST_API_KEY, TEST_API_SECRET).verify(token).video == grants


def test_agent_grants() -> None:
    agent = AgentGrants(dispatch_admin=True)
    endpoint = AgentEndpointGrants(call=True, agent_name="my-agent")
    thread = AgentThreadGrants(thread_ids=["t1"], read=True, write=True, sql=True)
    database = AgentDatabaseGrants(
        database_ids=["DB_1"], read=True, delete=True, create=True, list=True
    )

    token = (
        AccessToken(TEST_API_KEY, TEST_API_SECRET)
        .with_agent_grants(agent)
        .with_agent_endpoint_grants(endpoint)
        .with_agent_thread_grants(thread)
        .with_agent_database_grants(database)
        .to_jwt()
    )

    decoded = jwt.decode(token, options={"verify_signature": False})
    assert decoded["agentThread"]["threadIds"] == ["t1"]
    assert decoded["agentEndpoint"]["agentName"] == "my-agent"
    assert decoded["agentThread"]["sql"] is True
    assert decoded["agentDatabase"] == {
        "databaseIds": ["DB_1"],
        "read": True,
        "write": False,
        "delete": True,
        "create": True,
        "list": True,
    }
    assert decoded["agent"]["dispatchAdmin"] is True
    assert "databaseAdmin" not in decoded["agent"]

    claims = TokenVerifier(TEST_API_KEY, TEST_API_SECRET).verify(token)
    assert claims.agent == agent
    assert claims.agent_endpoint == endpoint
    assert claims.agent_thread == thread
    assert claims.agent_database == database


def test_agent_config() -> None:
    token = (
        AccessToken(TEST_API_KEY, TEST_API_SECRET)
        .with_identity("test_identity")
        .with_grants(VideoGrants(room_join=True, room="test_room"))
        .with_room_config(
            RoomConfiguration(
                agents=[RoomAgentDispatch(agent_name="test-agent")],
            ),
        )
        .to_jwt()
    )

    token_verifier = TokenVerifier(TEST_API_KEY, TEST_API_SECRET)
    claims = token_verifier.verify(token)
    # Verify the decoded claims match
    assert claims.room_config is not None
    assert claims.room_config.agents[0].agent_name == "test-agent"

    # Split token into header.payload.signature
    parts = token.split(".")
    import base64
    import json

    # Decode the payload (middle part)
    payload = parts[1]
    # Add padding if needed
    padding = len(payload) % 4
    if padding:
        payload += "=" * (4 - padding)
    decoded = base64.b64decode(payload)
    payload_json = json.loads(decoded)
    print(decoded)

    # Verify the room_config and agents were encoded correctly
    assert "roomConfig" in payload_json
    assert "agents" in payload_json["roomConfig"]
    assert len(payload_json["roomConfig"]["agents"]) == 1
    assert payload_json["roomConfig"]["agents"][0]["agentName"] == "test-agent"


def test_verify_token_invalid() -> None:
    token = AccessToken(TEST_API_KEY, TEST_API_SECRET).with_identity("test_identity").to_jwt()

    token_verifier = TokenVerifier(TEST_API_KEY, "invalid_secret-padded-to-32-bytes-long")
    with pytest.raises(Exception):
        token_verifier.verify(token)

    token_verifier = TokenVerifier("invalid_key", TEST_API_SECRET)
    with pytest.raises(Exception):
        token_verifier.verify(token)


def test_verify_token_padded_signature() -> None:
    # PyJWT 2.15.0 rejected valid tokens with trailing Base64URL padding.
    token = AccessToken(TEST_API_KEY, TEST_API_SECRET).with_identity("test_identity").to_jwt()
    header, payload, signature = token.split(".")
    signature += "=" * (-len(signature) % 4)
    claims = TokenVerifier(TEST_API_KEY, TEST_API_SECRET).verify(f"{header}.{payload}.{signature}")
    assert claims.identity == "test_identity"


def test_verify_token_expired() -> None:
    token = (
        AccessToken(TEST_API_KEY, TEST_API_SECRET)
        .with_identity("test_identity")
        .with_ttl(datetime.timedelta(seconds=-1))
        .to_jwt()
    )

    token_verifier = TokenVerifier(
        TEST_API_KEY, TEST_API_SECRET, leeway=datetime.timedelta(seconds=0)
    )
    with pytest.raises(Exception):
        token_verifier.verify(token)


def test_verify_token_missing_exp() -> None:
    now = calendar.timegm(datetime.datetime.now(datetime.timezone.utc).utctimetuple())
    token = jwt.encode(
        {"sub": "test_identity", "iss": TEST_API_KEY, "nbf": now},
        TEST_API_SECRET,
        algorithm="HS256",
    )

    token_verifier = TokenVerifier(TEST_API_KEY, TEST_API_SECRET)
    with pytest.raises(Exception):
        token_verifier.verify(token)


def test_verify_token_preserves_kind_and_observability() -> None:
    token = (
        AccessToken(TEST_API_KEY, TEST_API_SECRET)
        .with_identity("test_identity")
        .with_kind("agent")
        .with_observability_grants(ObservabilityGrants(write=True))
        .to_jwt()
    )

    claims = TokenVerifier(TEST_API_KEY, TEST_API_SECRET).verify(token)
    assert claims.kind == "agent"
    assert claims.observability is not None
    assert claims.observability.write is True


def test_verify_token_omitted_grants_are_none() -> None:
    token = AccessToken(TEST_API_KEY, TEST_API_SECRET).with_identity("test_identity").to_jwt()

    claims = TokenVerifier(TEST_API_KEY, TEST_API_SECRET).verify(token)
    assert claims.identity == "test_identity"
    assert claims.video is None
    assert claims.sip is None
    assert claims.inference is None
    assert claims.observability is None
    assert claims.agent is None
    assert claims.agent_endpoint is None
    assert claims.agent_thread is None
    assert claims.agent_database is None


def test_verify_token_with_only_inference_grants() -> None:
    inference = InferenceGrants(perform=True)
    token = (
        AccessToken(TEST_API_KEY, TEST_API_SECRET)
        .with_identity("test_identity")
        .with_inference_grants(inference)
        .to_jwt()
    )

    claims = TokenVerifier(TEST_API_KEY, TEST_API_SECRET).verify(token)
    assert claims.identity == "test_identity"
    assert claims.inference == inference
    assert claims.video is None
    assert claims.sip is None
    assert claims.observability is None


def _claims_token() -> AccessToken:
    return (
        AccessToken(TEST_API_KEY, TEST_API_SECRET)
        .with_identity("test_identity")
        .with_name("test_name")
        .with_kind("agent")
        .with_metadata("test_metadata")
        .with_attributes({"key1": "value1"})
        .with_grants(VideoGrants(room_join=True, room="test_room", can_publish_data=False))
        .with_sip_grants(SIPGrants(call=True))
        .with_room_config(RoomConfiguration(agents=[RoomAgentDispatch(agent_name="test-agent")]))
    )


def test_claims_json_matches_signed_payload() -> None:
    claims = json.loads(_claims_token().to_claims_json())
    payload = jwt.decode(_claims_token().to_jwt(), options={"verify_signature": False})

    # the claims the signer sets are left out; the identity is in `identity`
    assert claims == {k: v for k, v in payload.items() if k not in ("iss", "sub", "nbf", "exp")} | {
        "identity": "test_identity"
    }
    assert claims["video"] == {
        "roomJoin": True,
        "room": "test_room",
        "canPublish": True,
        "canSubscribe": True,
        "canPublishData": False,
    }
    assert claims["kind"] == "agent"


def test_claims_json_without_key_or_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LIVEKIT_API_KEY", raising=False)
    monkeypatch.delenv("LIVEKIT_API_SECRET", raising=False)

    token = AccessToken().with_identity("test_identity").with_grants(VideoGrants(room_list=True))
    assert json.loads(token.to_claims_json())["identity"] == "test_identity"
    with pytest.raises(ValueError, match="api_key and api_secret must be set"):
        token.to_jwt()
