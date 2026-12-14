from __future__ import annotations

import aiohttp
from typing import Optional

from livekit.protocol.connector_whatsapp import (
    DialWhatsAppCallRequest,
    DialWhatsAppCallResponse,
    DisconnectWhatsAppCallRequest,
    DisconnectWhatsAppCallResponse,
    ConnectWhatsAppCallRequest,
    ConnectWhatsAppCallResponse,
    AcceptWhatsAppCallRequest,
    AcceptWhatsAppCallResponse,
)
from livekit.protocol.connector_twilio import (
    ConnectTwilioCallRequest,
    ConnectTwilioCallResponse,
)
from livekit.protocol.connector import (
    StartConnectorSensitiveInputRequest,
    StopConnectorSensitiveInputRequest,
    ListConnectorSensitiveInputsRequest,
)
from livekit.protocol.models import (
    SensitiveInputInfo,
    StopSensitiveInputResponse,
    ListSensitiveInputsResponse,
)
from ._service import Service
from ._dial_timeout import DEFAULT_RINGING_TIMEOUT
from .access_token import VideoGrants
from .twirp_client import ServerError, _as_sensitive_input_error

SVC = "Connector"
"""@private"""


class ConnectorService(Service):
    """Client for LiveKit Connector Service API

    Recommended way to use this service is via `livekit.api.LiveKitAPI`:

    ```python
    from livekit import api
    lkapi = api.LiveKitAPI()
    connector_service = lkapi.connector
    ```
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        api_key: str,
        api_secret: str,
        failover: bool = True,
        timeout: Optional[aiohttp.ClientTimeout] = None,
    ):
        super().__init__(session, url, api_key, api_secret, failover=failover, timeout=timeout)

    async def dial_whatsapp_call(
        self, request: DialWhatsAppCallRequest
    ) -> DialWhatsAppCallResponse:
        """
        Initiate an outbound WhatsApp call

        Args:
            request: DialWhatsAppCallRequest containing call parameters

        Returns:
            DialWhatsAppCallResponse with the WhatsApp call ID and room name
        """
        return await self._client.request(
            SVC,
            "DialWhatsAppCall",
            request,
            await self._auth_header(VideoGrants(room_create=True)),
            DialWhatsAppCallResponse,
        )

    async def disconnect_whatsapp_call(
        self, request: DisconnectWhatsAppCallRequest
    ) -> DisconnectWhatsAppCallResponse:
        """
        Disconnect an active WhatsApp call

        Args:
            request: DisconnectWhatsAppCallRequest containing the call ID to disconnect

        Returns:
            DisconnectWhatsAppCallResponse (empty response)
        """
        return await self._client.request(
            SVC,
            "DisconnectWhatsAppCall",
            request,
            await self._auth_header(VideoGrants(room_create=True)),
            DisconnectWhatsAppCallResponse,
        )

    async def connect_whatsapp_call(
        self, request: ConnectWhatsAppCallRequest
    ) -> ConnectWhatsAppCallResponse:
        """
        Connect a WhatsApp call with SDP information

        Args:
            request: ConnectWhatsAppCallRequest containing call ID and SDP

        Returns:
            ConnectWhatsAppCallResponse (empty response)
        """
        return await self._client.request(
            SVC,
            "ConnectWhatsAppCall",
            request,
            await self._auth_header(VideoGrants(room_create=True)),
            ConnectWhatsAppCallResponse,
        )

    async def accept_whatsapp_call(
        self,
        request: AcceptWhatsAppCallRequest,
        *,
        timeout: Optional[float] = None,
    ) -> AcceptWhatsAppCallResponse:
        """
        Accept an inbound WhatsApp call

        Args:
            request: AcceptWhatsAppCallRequest containing call parameters and SDP
            timeout: Optional request timeout in seconds. When the request waits
                for the inbound party to join (wait_until_answered), it defaults
                to the standard ring window.

        Returns:
            AcceptWhatsAppCallResponse with the room name
        """
        client_timeout: Optional[aiohttp.ClientTimeout] = None
        if request.wait_until_answered:
            # Waiting for the inbound party to join can block, so default the
            # request timeout to the standard ring window; the caller overrides
            # via timeout.
            client_timeout = aiohttp.ClientTimeout(
                total=timeout if timeout else DEFAULT_RINGING_TIMEOUT
            )
        elif timeout:
            client_timeout = aiohttp.ClientTimeout(total=timeout)

        return await self._client.request(
            SVC,
            "AcceptWhatsAppCall",
            request,
            await self._auth_header(VideoGrants(room_create=True)),
            AcceptWhatsAppCallResponse,
            timeout=client_timeout,
        )

    async def connect_twilio_call(
        self, request: ConnectTwilioCallRequest
    ) -> ConnectTwilioCallResponse:
        """
        Connect a Twilio call to a LiveKit room

        Args:
            request: ConnectTwilioCallRequest containing call parameters

        Returns:
            ConnectTwilioCallResponse with the websocket URL for Twilio media stream
        """
        return await self._client.request(
            SVC,
            "ConnectTwilioCall",
            request,
            await self._auth_header(VideoGrants(room_create=True)),
            ConnectTwilioCallResponse,
        )

    async def start_connector_sensitive_input(
        self, request: StartConnectorSensitiveInputRequest
    ) -> SensitiveInputInfo:
        """Start sensitive input on a WhatsApp or Twilio call. Until every sensitive
        input on the call is stopped, the caller's voice is silenced and their keypad
        digits reach only participants granted
        ``can_receive_sensitive_data=["call_input"]``.

        LiveKit Cloud only.

        Args:
            request: The call, by exactly one of ``whatsapp_call_id``
                (``DialWhatsAppCallResponse.whatsapp_call_id``, or the ID passed to
                ``AcceptWhatsAppCall``) or ``twilio_call_id``
                (``ConnectTwilioCallResponse.call_id``, not Twilio's CallSid).

        Returns:
            The new sensitive input, with the ``sensitive_input_id`` to stop it with.

        Raises:
            SensitiveInputServerError: The server refused the request for a reason in
                :attr:`SensitiveInputServerError.reason`, such as an unanswered call.
            ServerError: Any other server error.
        """
        try:
            return await self._client.request(
                SVC,
                "StartConnectorSensitiveInput",
                request,
                await self._auth_header(VideoGrants(room_create=True)),
                SensitiveInputInfo,
            )
        except ServerError as e:
            raise _as_sensitive_input_error(e) from None

    async def stop_connector_sensitive_input(
        self, request: StopConnectorSensitiveInputRequest
    ) -> StopSensitiveInputResponse:
        """Stop a sensitive input on a WhatsApp or Twilio call. Stopping one that is
        already stopped succeeds.

        LiveKit Cloud only.

        Args:
            request: The ``sensitive_input_id`` returned by
                :meth:`start_connector_sensitive_input`, and the call by exactly one of
                ``whatsapp_call_id`` (``DialWhatsAppCallResponse.whatsapp_call_id``, or
                the ID passed to ``AcceptWhatsAppCall``) or ``twilio_call_id``
                (``ConnectTwilioCallResponse.call_id``, not Twilio's CallSid).

        Returns:
            An empty response.

        Raises:
            SensitiveInputServerError: The server refused the request for a reason in
                :attr:`SensitiveInputServerError.reason`, for example because
                the call has no sensitive input with this id.
            ServerError: Any other server error.
        """
        try:
            return await self._client.request(
                SVC,
                "StopConnectorSensitiveInput",
                request,
                await self._auth_header(VideoGrants(room_create=True)),
                StopSensitiveInputResponse,
            )
        except ServerError as e:
            raise _as_sensitive_input_error(e) from None

    async def list_connector_sensitive_inputs(
        self, request: ListConnectorSensitiveInputsRequest
    ) -> ListSensitiveInputsResponse:
        """List the sensitive inputs active on a WhatsApp or Twilio call.

        LiveKit Cloud only.

        Args:
            request: The call, by exactly one of ``whatsapp_call_id``
                (``DialWhatsAppCallResponse.whatsapp_call_id``, or the ID passed to
                ``AcceptWhatsAppCall``) or ``twilio_call_id``
                (``ConnectTwilioCallResponse.call_id``, not Twilio's CallSid).

        Returns:
            The active sensitive inputs in ``sensitive_inputs``.

        Raises:
            SensitiveInputServerError: The server refused the request for a reason in
                :attr:`SensitiveInputServerError.reason`, for example because
                the call is not found.
            ServerError: Any other server error.
        """
        try:
            return await self._client.request(
                SVC,
                "ListConnectorSensitiveInputs",
                request,
                await self._auth_header(VideoGrants(room_create=True)),
                ListSensitiveInputsResponse,
            )
        except ServerError as e:
            raise _as_sensitive_input_error(e) from None
