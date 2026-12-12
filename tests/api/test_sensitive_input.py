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

"""Sensitive input errors: every sensitive input method raises SensitiveInputServerError,
with its reason, for a refusal that carries one, and a plain ServerError otherwise."""

import asyncio
from typing import Any, Awaitable, Callable, Dict, List, Optional

import pytest
from aiohttp import web

from livekit import api
from livekit.api.twirp_client import SensitiveInputServerError, ServerError
from livekit.protocol.models import SensitiveInputErrorReason


# The six sensitive input methods, each with the Twirp path it must call.
_SENSITIVE_INPUT_CALLS: List[Any] = [
    pytest.param(
        lambda lk: lk.sip.start_sip_sensitive_input(
            api.StartSIPSensitiveInputRequest(sip_call_id="SCL_abc123")
        ),
        "livekit.SIP/StartSIPSensitiveInput",
        id="start_sip_sensitive_input",
    ),
    pytest.param(
        lambda lk: lk.sip.stop_sip_sensitive_input(
            api.StopSIPSensitiveInputRequest(
                sip_call_id="SCL_abc123", sensitive_input_id="SI_abc123"
            )
        ),
        "livekit.SIP/StopSIPSensitiveInput",
        id="stop_sip_sensitive_input",
    ),
    pytest.param(
        lambda lk: lk.sip.list_sip_sensitive_inputs(
            api.ListSIPSensitiveInputsRequest(sip_call_id="SCL_abc123")
        ),
        "livekit.SIP/ListSIPSensitiveInputs",
        id="list_sip_sensitive_inputs",
    ),
    pytest.param(
        lambda lk: lk.connector.start_connector_sensitive_input(
            api.StartConnectorSensitiveInputRequest(twilio_call_id="CALL_TWabc123")
        ),
        "livekit.Connector/StartConnectorSensitiveInput",
        id="start_connector_sensitive_input",
    ),
    pytest.param(
        lambda lk: lk.connector.stop_connector_sensitive_input(
            api.StopConnectorSensitiveInputRequest(
                twilio_call_id="CALL_TWabc123", sensitive_input_id="SI_abc123"
            )
        ),
        "livekit.Connector/StopConnectorSensitiveInput",
        id="stop_connector_sensitive_input",
    ),
    pytest.param(
        lambda lk: lk.connector.list_connector_sensitive_inputs(
            api.ListConnectorSensitiveInputsRequest(whatsapp_call_id="wacid.HBgLABC")
        ),
        "livekit.Connector/ListConnectorSensitiveInputs",
        id="list_connector_sensitive_inputs",
    ),
]


async def _call_against_error(
    call: Callable[[api.LiveKitAPI], Awaitable[Any]],
    status: int,
    body: Dict[str, Any],
    paths: List[str],
) -> Exception:
    """Run ``call`` against a local Twirp server that answers every request with
    ``status`` and the JSON error ``body``, and return what it raised."""

    async def handler(request: web.Request) -> web.Response:
        paths.append(request.path)
        return web.json_response(body, status=status)

    app = web.Application()
    app.router.add_post("/{tail:.*}", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    try:
        async with api.LiveKitAPI(
            f"http://127.0.0.1:{port}", "test-key", "test-secret-at-least-32-bytes-long"
        ) as lk:
            await call(lk)
    except Exception as e:
        return e
    finally:
        await runner.cleanup()
    raise AssertionError("expected the call to raise")


def _raised(
    call: Callable[[api.LiveKitAPI], Awaitable[Any]],
    path: str,
    *,
    status: int,
    code: str,
    msg: str,
    meta: Optional[Dict[str, str]] = None,
) -> Exception:
    body: Dict[str, Any] = {"code": code, "msg": msg}
    if meta is not None:
        body["meta"] = meta
    paths: List[str] = []
    err = asyncio.run(_call_against_error(call, status, body, paths))
    assert paths == [f"/twirp/{path}"]
    return err


@pytest.mark.parametrize(("call", "path"), _SENSITIVE_INPUT_CALLS)
@pytest.mark.parametrize(
    ("reason_name", "reason"),
    [
        pytest.param(
            "SIE_CALL_NOT_ANSWERED",
            SensitiveInputErrorReason.SIE_CALL_NOT_ANSWERED,
            id="known_reason",
        ),
        pytest.param(
            "SIE_FROM_A_NEWER_SERVER", SensitiveInputErrorReason.SIE_UNKNOWN, id="unknown_reason"
        ),
    ],
)
def test_sensitive_input_refusal_raises_sensitive_input_server_error(
    call: Callable[[api.LiveKitAPI], Awaitable[Any]],
    path: str,
    reason_name: str,
    reason: int,
) -> None:
    meta = {"sensitive_input_reason": reason_name, "sip_call_id": "SCL_abc123"}
    err = _raised(
        call, path, status=412, code="failed_precondition", msg="call not answered", meta=meta
    )
    assert isinstance(err, SensitiveInputServerError)
    assert err.reason == reason
    assert err.code == "failed_precondition"
    assert err.message == "call not answered"
    assert err.status == 412
    assert err.metadata == meta
    assert str(err).startswith("SensitiveInputServerError(")


@pytest.mark.parametrize(("call", "path"), _SENSITIVE_INPUT_CALLS)
def test_sensitive_input_other_error_stays_server_error(
    call: Callable[[api.LiveKitAPI], Awaitable[Any]],
    path: str,
) -> None:
    meta = {"sip_call_id": "SCL_abc123"}
    err = _raised(call, path, status=404, code="not_found", msg="no such call", meta=meta)
    assert type(err) is ServerError
    assert err.code == "not_found"
    assert err.message == "no such call"
    assert err.status == 404
    assert err.metadata == meta
    assert str(err).startswith("ServerError(")
