from __future__ import annotations

import aiohttp
import warnings
from typing import Optional

from livekit.protocol.models import ListUpdate
from livekit.protocol.sip import (
    SIPOutboundConfig,
    SIPTrunkInfo,
    CreateSIPInboundTrunkRequest,
    UpdateSIPInboundTrunkRequest,
    SIPInboundTrunkInfo,
    SIPInboundTrunkUpdate,
    CreateSIPOutboundTrunkRequest,
    UpdateSIPOutboundTrunkRequest,
    SIPOutboundTrunkInfo,
    SIPOutboundTrunkUpdate,
    ListSIPInboundTrunkRequest,
    ListSIPInboundTrunkResponse,
    ListSIPOutboundTrunkRequest,
    ListSIPOutboundTrunkResponse,
    DeleteSIPTrunkRequest,
    SIPDispatchRule,
    SIPDispatchRuleInfo,
    SIPDispatchRuleUpdate,
    CreateSIPDispatchRuleRequest,
    UpdateSIPDispatchRuleRequest,
    ListSIPDispatchRuleRequest,
    ListSIPDispatchRuleResponse,
    DeleteSIPDispatchRuleRequest,
    CreateSIPParticipantRequest,
    TransferSIPParticipantRequest,
    TransferSIPParticipantResponse,
    SIPParticipantInfo,
    SIPTransport,
    SIPMediaConfig,
    StartSIPSensitiveInputRequest,
    StopSIPSensitiveInputRequest,
    ListSIPSensitiveInputsRequest,
)
from livekit.protocol.models import (
    SensitiveInputInfo,
    StopSensitiveInputResponse,
    ListSensitiveInputsResponse,
)
from ._service import Service
from .twirp_client import SipCallError, ServerError, _as_sensitive_input_error
from ._dial_timeout import (
    dial_timeout as _dial_timeout,
    pin_ringing_timeout as _pin_ringing_timeout,
)
from .access_token import VideoGrants, SIPGrants

SVC = "SIP"
"""@private"""


def _as_sip_error(err: ServerError) -> ServerError:
    """Surface a SIP dialing or transfer failure as a SipCallError so callers can
    branch on the SIP status or the transfer reason; other failures (auth,
    validation) are returned unchanged."""
    if "sip_status_code" in err.metadata or "sip_transfer_reason" in err.metadata:
        return SipCallError.from_server_error(err)
    return err


class SipService(Service):
    """Client for LiveKit SIP Service API

    Recommended way to use this service is via `livekit.api.LiveKitAPI`:

    ```python
    from livekit import api
    lkapi = api.LiveKitAPI()
    sip_service = lkapi.sip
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

    async def create_inbound_trunk(
        self, create: CreateSIPInboundTrunkRequest
    ) -> SIPInboundTrunkInfo:
        """Create a new SIP inbound trunk.

        Args:
            create: Request containing trunk details

        Returns:
            Created SIP inbound trunk
        """
        return await self._client.request(
            SVC,
            "CreateSIPInboundTrunk",
            create,
            await self._admin_headers(),
            SIPInboundTrunkInfo,
        )

    async def create_sip_inbound_trunk(
        self, create: CreateSIPInboundTrunkRequest
    ) -> SIPInboundTrunkInfo:
        """Create a new SIP inbound trunk.

        .. deprecated::
           Use :meth:`create_inbound_trunk` instead.

        Args:
            create: Request containing trunk details

        Returns:
            Created SIP inbound trunk
        """
        warnings.warn(
            "create_sip_inbound_trunk is deprecated, use create_inbound_trunk instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.create_inbound_trunk(create)

    async def update_inbound_trunk(
        self,
        trunk_id: str,
        trunk: SIPInboundTrunkInfo,
    ) -> SIPInboundTrunkInfo:
        """Updates an existing SIP inbound trunk by replacing it entirely.

        Args:
            trunk_id: ID of the SIP inbound trunk to update
            trunk: SIP inbound trunk to update with

        Returns:
            Updated SIP inbound trunk
        """
        return await self._client.request(
            SVC,
            "UpdateSIPInboundTrunk",
            UpdateSIPInboundTrunkRequest(
                sip_trunk_id=trunk_id,
                replace=trunk,
            ),
            await self._admin_headers(),
            SIPInboundTrunkInfo,
        )

    async def update_sip_inbound_trunk(
        self,
        trunk_id: str,
        trunk: SIPInboundTrunkInfo,
    ) -> SIPInboundTrunkInfo:
        """Updates an existing SIP inbound trunk by replacing it entirely.

        .. deprecated::
           Use :meth:`update_inbound_trunk` instead.

        Args:
            trunk_id: ID of the SIP inbound trunk to update
            trunk: SIP inbound trunk to update with

        Returns:
            Updated SIP inbound trunk
        """
        warnings.warn(
            "update_sip_inbound_trunk is deprecated, use update_inbound_trunk instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.update_inbound_trunk(trunk_id, trunk)

    async def update_inbound_trunk_fields(
        self,
        trunk_id: str,
        *,
        numbers: Optional[ListUpdate | list[str]] = None,
        allowed_addresses: Optional[ListUpdate | list[str]] = None,
        allowed_numbers: Optional[ListUpdate | list[str]] = None,
        auth_username: Optional[str] = None,
        auth_password: Optional[str] = None,
        name: Optional[str] = None,
        metadata: Optional[str] = None,
        media: Optional[SIPMediaConfig] = None,
    ) -> SIPInboundTrunkInfo:
        """Updates specific fields of an existing SIP inbound trunk.

        Only provided fields will be updated.
        """
        update = SIPInboundTrunkUpdate(
            auth_username=auth_username,
            auth_password=auth_password,
            name=name,
            metadata=metadata,
            media=media,
        )
        if numbers is not None:
            if isinstance(numbers, ListUpdate):
                update.numbers.set.extend(numbers.set)
                update.numbers.add.extend(numbers.add)
                update.numbers.remove.extend(numbers.remove)
            else:
                update.numbers.set.extend(numbers)
        if allowed_addresses is not None:
            if isinstance(allowed_addresses, ListUpdate):
                update.allowed_addresses.set.extend(allowed_addresses.set)
                update.allowed_addresses.add.extend(allowed_addresses.add)
                update.allowed_addresses.remove.extend(allowed_addresses.remove)
            else:
                update.allowed_addresses.set.extend(allowed_addresses)
        if allowed_numbers is not None:
            if isinstance(allowed_numbers, ListUpdate):
                update.allowed_numbers.set.extend(allowed_numbers.set)
                update.allowed_numbers.add.extend(allowed_numbers.add)
                update.allowed_numbers.remove.extend(allowed_numbers.remove)
            else:
                update.allowed_numbers.set.extend(allowed_numbers)

        return await self._client.request(
            SVC,
            "UpdateSIPInboundTrunk",
            UpdateSIPInboundTrunkRequest(
                sip_trunk_id=trunk_id,
                update=update,
            ),
            await self._admin_headers(),
            SIPInboundTrunkInfo,
        )

    async def update_sip_inbound_trunk_fields(
        self,
        trunk_id: str,
        *,
        numbers: Optional[list[str]] = None,
        allowed_addresses: Optional[list[str]] = None,
        allowed_numbers: Optional[list[str]] = None,
        auth_username: Optional[str] = None,
        auth_password: Optional[str] = None,
        name: Optional[str] = None,
        metadata: Optional[str] = None,
    ) -> SIPInboundTrunkInfo:
        """Updates specific fields of an existing SIP inbound trunk.

        .. deprecated::
           Use :meth:`update_inbound_trunk_fields` instead.

        Only provided fields will be updated.
        """
        warnings.warn(
            "update_sip_inbound_trunk_fields is deprecated, use update_inbound_trunk_fields instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.update_inbound_trunk_fields(
            trunk_id,
            numbers=numbers,
            allowed_addresses=allowed_addresses,
            allowed_numbers=allowed_numbers,
            auth_username=auth_username,
            auth_password=auth_password,
            name=name,
            metadata=metadata,
        )

    async def create_outbound_trunk(
        self, create: CreateSIPOutboundTrunkRequest
    ) -> SIPOutboundTrunkInfo:
        """Create a new SIP outbound trunk.

        Args:
            create: Request containing trunk details

        Returns:
            Created SIP outbound trunk
        """
        return await self._client.request(
            SVC,
            "CreateSIPOutboundTrunk",
            create,
            await self._admin_headers(),
            SIPOutboundTrunkInfo,
        )

    async def create_sip_outbound_trunk(
        self, create: CreateSIPOutboundTrunkRequest
    ) -> SIPOutboundTrunkInfo:
        """Create a new SIP outbound trunk.

        .. deprecated::
           Use :meth:`create_outbound_trunk` instead.

        Args:
            create: Request containing trunk details

        Returns:
            Created SIP outbound trunk
        """
        warnings.warn(
            "create_sip_outbound_trunk is deprecated, use create_outbound_trunk instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.create_outbound_trunk(create)

    async def update_outbound_trunk(
        self,
        trunk_id: str,
        trunk: SIPOutboundTrunkInfo,
    ) -> SIPOutboundTrunkInfo:
        """Updates an existing SIP outbound trunk by replacing it entirely.

        Args:
            trunk_id: ID of the SIP outbound trunk to update
            trunk: SIP outbound trunk to update with

        Returns:
            Updated SIP outbound trunk
        """
        return await self._client.request(
            SVC,
            "UpdateSIPOutboundTrunk",
            UpdateSIPOutboundTrunkRequest(
                sip_trunk_id=trunk_id,
                replace=trunk,
            ),
            await self._admin_headers(),
            SIPOutboundTrunkInfo,
        )

    async def update_sip_outbound_trunk(
        self,
        trunk_id: str,
        trunk: SIPOutboundTrunkInfo,
    ) -> SIPOutboundTrunkInfo:
        """Updates an existing SIP outbound trunk by replacing it entirely.

        .. deprecated::
           Use :meth:`update_outbound_trunk` instead.

        Args:
            trunk_id: ID of the SIP outbound trunk to update
            trunk: SIP outbound trunk to update with

        Returns:
            Updated SIP outbound trunk
        """
        warnings.warn(
            "update_sip_outbound_trunk is deprecated, use update_outbound_trunk instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.update_outbound_trunk(trunk_id, trunk)

    async def update_outbound_trunk_fields(
        self,
        trunk_id: str,
        *,
        address: str | None = None,
        transport: SIPTransport | None = None,
        numbers: Optional[ListUpdate | list[str]] = None,
        auth_username: str | None = None,
        auth_password: str | None = None,
        name: str | None = None,
        metadata: str | None = None,
        media: Optional[SIPMediaConfig] = None,
    ) -> SIPOutboundTrunkInfo:
        """Updates specific fields of an existing SIP outbound trunk.

        Only provided fields will be updated.
        """
        update = SIPOutboundTrunkUpdate(
            address=address,
            transport=transport,
            auth_username=auth_username,
            auth_password=auth_password,
            name=name,
            metadata=metadata,
            media=media,
        )
        if numbers is not None:
            if isinstance(numbers, ListUpdate):
                update.numbers.set.extend(numbers.set)
                update.numbers.add.extend(numbers.add)
                update.numbers.remove.extend(numbers.remove)
            else:
                update.numbers.set.extend(numbers)

        return await self._client.request(
            SVC,
            "UpdateSIPOutboundTrunk",
            UpdateSIPOutboundTrunkRequest(
                sip_trunk_id=trunk_id,
                update=update,
            ),
            await self._admin_headers(),
            SIPOutboundTrunkInfo,
        )

    async def update_sip_outbound_trunk_fields(
        self,
        trunk_id: str,
        *,
        address: str | None = None,
        transport: SIPTransport | None = None,
        numbers: list[str] | None = None,
        auth_username: str | None = None,
        auth_password: str | None = None,
        name: str | None = None,
        metadata: str | None = None,
    ) -> SIPOutboundTrunkInfo:
        """Updates specific fields of an existing SIP outbound trunk.

        .. deprecated::
           Use :meth:`update_outbound_trunk_fields` instead.

        Only provided fields will be updated.
        """
        warnings.warn(
            "update_sip_outbound_trunk_fields is deprecated, use update_outbound_trunk_fields instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.update_outbound_trunk_fields(
            trunk_id,
            address=address,
            transport=transport,
            numbers=numbers,
            auth_username=auth_username,
            auth_password=auth_password,
            name=name,
            metadata=metadata,
        )

    async def list_inbound_trunk(
        self, list: ListSIPInboundTrunkRequest
    ) -> ListSIPInboundTrunkResponse:
        """List SIP inbound trunks with optional filtering.

        Args:
            list: Request with optional filtering parameters

        Returns:
            Response containing list of SIP inbound trunks
        """
        return await self._client.request(
            SVC,
            "ListSIPInboundTrunk",
            list,
            await self._admin_headers(),
            ListSIPInboundTrunkResponse,
        )

    async def list_sip_inbound_trunk(
        self, list: ListSIPInboundTrunkRequest
    ) -> ListSIPInboundTrunkResponse:
        """List SIP inbound trunks with optional filtering.

        .. deprecated::
           Use :meth:`list_inbound_trunk` instead.

        Args:
            list: Request with optional filtering parameters

        Returns:
            Response containing list of SIP inbound trunks
        """
        warnings.warn(
            "list_sip_inbound_trunk is deprecated, use list_inbound_trunk instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.list_inbound_trunk(list)

    async def list_outbound_trunk(
        self, list: ListSIPOutboundTrunkRequest
    ) -> ListSIPOutboundTrunkResponse:
        """List SIP outbound trunks with optional filtering.

        Args:
            list: Request with optional filtering parameters

        Returns:
            Response containing list of SIP outbound trunks
        """
        return await self._client.request(
            SVC,
            "ListSIPOutboundTrunk",
            list,
            await self._admin_headers(),
            ListSIPOutboundTrunkResponse,
        )

    async def list_sip_outbound_trunk(
        self, list: ListSIPOutboundTrunkRequest
    ) -> ListSIPOutboundTrunkResponse:
        """List SIP outbound trunks with optional filtering.

        .. deprecated::
           Use :meth:`list_outbound_trunk` instead.

        Args:
            list: Request with optional filtering parameters

        Returns:
            Response containing list of SIP outbound trunks
        """
        warnings.warn(
            "list_sip_outbound_trunk is deprecated, use list_outbound_trunk instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.list_outbound_trunk(list)

    async def delete_trunk(self, delete: DeleteSIPTrunkRequest) -> SIPTrunkInfo:
        """Delete a SIP trunk.

        Args:
            delete: Request containing trunk ID to delete

        Returns:
            Deleted trunk information
        """
        return await self._client.request(
            SVC,
            "DeleteSIPTrunk",
            delete,
            await self._admin_headers(),
            SIPTrunkInfo,
        )

    async def delete_sip_trunk(self, delete: DeleteSIPTrunkRequest) -> SIPTrunkInfo:
        """Delete a SIP trunk.

        .. deprecated::
           Use :meth:`delete_trunk` instead.

        Args:
            delete: Request containing trunk ID to delete

        Returns:
            Deleted trunk information
        """
        warnings.warn(
            "delete_sip_trunk is deprecated, use delete_trunk instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.delete_trunk(delete)

    async def create_dispatch_rule(
        self, create: CreateSIPDispatchRuleRequest
    ) -> SIPDispatchRuleInfo:
        """Create a new SIP dispatch rule.

        Args:
            create: Request containing rule details

        Returns:
            Created SIP dispatch rule
        """
        return await self._client.request(
            SVC,
            "CreateSIPDispatchRule",
            create,
            await self._admin_headers(),
            SIPDispatchRuleInfo,
        )

    async def create_sip_dispatch_rule(
        self, create: CreateSIPDispatchRuleRequest
    ) -> SIPDispatchRuleInfo:
        """Create a new SIP dispatch rule.

        .. deprecated::
           Use :meth:`create_dispatch_rule` instead.

        Args:
            create: Request containing rule details

        Returns:
            Created SIP dispatch rule
        """
        warnings.warn(
            "create_sip_dispatch_rule is deprecated, use create_dispatch_rule instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.create_dispatch_rule(create)

    async def update_dispatch_rule(
        self,
        rule_id: str,
        rule: SIPDispatchRuleInfo,
    ) -> SIPDispatchRuleInfo:
        """Updates an existing SIP dispatch rule by replacing it entirely.

        Args:
            rule_id: ID of the SIP dispatch rule to update
            rule: SIP dispatch rule to update with

        Returns:
            Updated SIP dispatch rule
        """
        return await self._client.request(
            SVC,
            "UpdateSIPDispatchRule",
            UpdateSIPDispatchRuleRequest(sip_dispatch_rule_id=rule_id, replace=rule),
            await self._admin_headers(),
            SIPDispatchRuleInfo,
        )

    async def update_sip_dispatch_rule(
        self,
        rule_id: str,
        rule: SIPDispatchRuleInfo,
    ) -> SIPDispatchRuleInfo:
        """Updates an existing SIP dispatch rule by replacing it entirely.

        .. deprecated::
           Use :meth:`update_dispatch_rule` instead.

        Args:
            rule_id: ID of the SIP dispatch rule to update
            rule: SIP dispatch rule to update with

        Returns:
            Updated SIP dispatch rule
        """
        warnings.warn(
            "update_sip_dispatch_rule is deprecated, use update_dispatch_rule instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.update_dispatch_rule(rule_id, rule)

    async def update_dispatch_rule_fields(
        self,
        rule_id: str,
        *,
        trunk_ids: Optional[ListUpdate | list[str]] = None,
        rule: Optional[SIPDispatchRule] = None,
        name: Optional[str] = None,
        metadata: Optional[str] = None,
        attributes: Optional[dict[str, str]] = None,
    ) -> SIPDispatchRuleInfo:
        """Updates specific fields of an existing SIP dispatch rule.

        Only provided fields will be updated.
        """
        update = SIPDispatchRuleUpdate(
            name=name,
            metadata=metadata,
            rule=rule,
            attributes=attributes,
        )
        if trunk_ids is not None:
            if isinstance(trunk_ids, ListUpdate):
                update.trunk_ids.set.extend(trunk_ids.set)
                update.trunk_ids.add.extend(trunk_ids.add)
                update.trunk_ids.remove.extend(trunk_ids.remove)
            else:
                update.trunk_ids.set.extend(trunk_ids)

        return await self._client.request(
            SVC,
            "UpdateSIPDispatchRule",
            UpdateSIPDispatchRuleRequest(sip_dispatch_rule_id=rule_id, update=update),
            await self._admin_headers(),
            SIPDispatchRuleInfo,
        )

    async def update_sip_dispatch_rule_fields(
        self,
        rule_id: str,
        *,
        trunk_ids: Optional[list[str]] = None,
        rule: Optional[SIPDispatchRule] = None,
        name: Optional[str] = None,
        metadata: Optional[str] = None,
        attributes: Optional[dict[str, str]] = None,
    ) -> SIPDispatchRuleInfo:
        """Updates specific fields of an existing SIP dispatch rule.

        .. deprecated::
           Use :meth:`update_dispatch_rule_fields` instead.

        Only provided fields will be updated.
        """
        warnings.warn(
            "update_sip_dispatch_rule_fields is deprecated, use update_dispatch_rule_fields instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.update_dispatch_rule_fields(
            rule_id,
            trunk_ids=trunk_ids,
            rule=rule,
            name=name,
            metadata=metadata,
            attributes=attributes,
        )

    async def list_dispatch_rule(
        self, list: ListSIPDispatchRuleRequest
    ) -> ListSIPDispatchRuleResponse:
        """List SIP dispatch rules with optional filtering.

        Args:
            list: Request with optional filtering parameters

        Returns:
            Response containing list of SIP dispatch rules
        """
        return await self._client.request(
            SVC,
            "ListSIPDispatchRule",
            list,
            await self._admin_headers(),
            ListSIPDispatchRuleResponse,
        )

    async def list_sip_dispatch_rule(
        self, list: ListSIPDispatchRuleRequest
    ) -> ListSIPDispatchRuleResponse:
        """List SIP dispatch rules with optional filtering.

        .. deprecated::
           Use :meth:`list_dispatch_rule` instead.

        Args:
            list: Request with optional filtering parameters

        Returns:
            Response containing list of SIP dispatch rules
        """
        warnings.warn(
            "list_sip_dispatch_rule is deprecated, use list_dispatch_rule instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.list_dispatch_rule(list)

    async def delete_dispatch_rule(
        self, delete: DeleteSIPDispatchRuleRequest
    ) -> SIPDispatchRuleInfo:
        """Delete a SIP dispatch rule.

        Args:
            delete: Request containing rule ID to delete

        Returns:
            Deleted rule information
        """
        return await self._client.request(
            SVC,
            "DeleteSIPDispatchRule",
            delete,
            await self._admin_headers(),
            SIPDispatchRuleInfo,
        )

    async def delete_sip_dispatch_rule(
        self, delete: DeleteSIPDispatchRuleRequest
    ) -> SIPDispatchRuleInfo:
        """Delete a SIP dispatch rule.

        .. deprecated::
           Use :meth:`delete_dispatch_rule` instead.

        Args:
            delete: Request containing rule ID to delete

        Returns:
            Deleted rule information
        """
        warnings.warn(
            "delete_sip_dispatch_rule is deprecated, use delete_dispatch_rule instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.delete_dispatch_rule(delete)

    async def create_sip_participant(
        self,
        create: CreateSIPParticipantRequest,
        *,
        timeout: Optional[float] = None,
        trunk_id: Optional[str] = None,
        outbound_trunk_config: Optional[SIPOutboundConfig] = None,
    ) -> SIPParticipantInfo:
        """Create a new SIP participant.

        Args:
            create: Request containing participant details
            timeout: Optional request timeout in seconds
            trunk_id: Optional SIP trunk ID to use for the participant
            outbound_trunk_config: Optional outbound trunk configuration for the participant

        Returns:
            Created SIP participant

        Raises:
            SIPError: If the SIP operation fails
        """
        client_timeout: Optional[aiohttp.ClientTimeout] = None
        if create.wait_until_answered:
            # Dialing a phone and waiting for an answer takes longer than a
            # normal call, and the request must outlast ringing. Pin the ring
            # window so the timeout doesn't depend on the server's default.
            _pin_ringing_timeout(create)
            client_timeout = aiohttp.ClientTimeout(total=_dial_timeout(timeout, create))
        elif timeout:
            # obey user specified timeout
            client_timeout = aiohttp.ClientTimeout(total=timeout)

        if trunk_id:
            create.sip_trunk_id = trunk_id

        if outbound_trunk_config:
            create.trunk = outbound_trunk_config

        try:
            return await self._client.request(
                SVC,
                "CreateSIPParticipant",
                create,
                await self._call_headers(),
                SIPParticipantInfo,
                timeout=client_timeout,
            )
        except ServerError as e:
            raise _as_sip_error(e) from None

    async def transfer_sip_participant(
        self,
        transfer: TransferSIPParticipantRequest,
        *,
        timeout: Optional[float] = None,
    ) -> TransferSIPParticipantResponse:
        """Transfer a SIP participant to another number or SIP endpoint.

        Args:
            transfer: Request containing transfer details
            timeout: Optional request timeout in seconds. Transferring dials a
                phone, which takes longer than normal, so it defaults to a
                longer timeout when unset.

        Returns:
            The outcome of the transfer: its id, status, reason, and the SIP
            status when the outcome came from a SIP response. A status other
            than successful means the transfer did not complete, even when no
            error was raised.
        """
        # Transferring a call dials a phone, which takes longer than a normal
        # call, so keep the request alive past ringing. Pin the ring window so the
        # timeout doesn't depend on the server's default.
        _pin_ringing_timeout(transfer)
        client_timeout = aiohttp.ClientTimeout(total=_dial_timeout(timeout, transfer))
        try:
            return await self._client.request(
                SVC,
                "TransferSIPParticipant",
                transfer,
                await self._auth_header(
                    VideoGrants(
                        room_admin=True,
                        room=transfer.room_name,
                    ),
                    sip=SIPGrants(call=True),
                ),
                TransferSIPParticipantResponse,
                timeout=client_timeout,
            )
        except ServerError as e:
            raise _as_sip_error(e) from None

    async def start_sip_sensitive_input(
        self, start: StartSIPSensitiveInputRequest
    ) -> SensitiveInputInfo:
        """Start sensitive input on a SIP call. Until every sensitive input on the call
        is stopped, the caller's voice is silenced and their keypad digits reach only
        participants granted ``can_receive_sensitive_data=["call_input"]``.

        LiveKit Cloud only.

        Args:
            start: The call, by ``sip_call_id`` (``SIPParticipantInfo.sip_call_id`` or
                the ``sip.callID`` participant attribute).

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
                "StartSIPSensitiveInput",
                start,
                await self._call_headers(),
                SensitiveInputInfo,
            )
        except ServerError as e:
            raise _as_sensitive_input_error(e) from None

    async def stop_sip_sensitive_input(
        self, stop: StopSIPSensitiveInputRequest
    ) -> StopSensitiveInputResponse:
        """Stop a sensitive input on a SIP call. Stopping one that is already stopped
        succeeds.

        LiveKit Cloud only.

        Args:
            stop: The ``sensitive_input_id`` returned by :meth:`start_sip_sensitive_input`,
                and the call, by ``sip_call_id`` (``SIPParticipantInfo.sip_call_id`` or
                the ``sip.callID`` participant attribute).

        Returns:
            An empty response.

        Raises:
            SensitiveInputServerError: The server refused the request for a reason in
                :attr:`SensitiveInputServerError.reason`, for example because the call
                has no sensitive input with this id.
            ServerError: Any other server error.
        """
        try:
            return await self._client.request(
                SVC,
                "StopSIPSensitiveInput",
                stop,
                await self._call_headers(),
                StopSensitiveInputResponse,
            )
        except ServerError as e:
            raise _as_sensitive_input_error(e) from None

    async def list_sip_sensitive_inputs(
        self, list: ListSIPSensitiveInputsRequest
    ) -> ListSensitiveInputsResponse:
        """List the sensitive inputs active on a SIP call.

        LiveKit Cloud only.

        Args:
            list: The call, by ``sip_call_id`` (``SIPParticipantInfo.sip_call_id`` or
                the ``sip.callID`` participant attribute).

        Returns:
            The active sensitive inputs in ``sensitive_inputs``.

        Raises:
            SensitiveInputServerError: The server refused the request for a reason in
                :attr:`SensitiveInputServerError.reason`, for example because the call
                is not found.
            ServerError: Any other server error.
        """
        try:
            return await self._client.request(
                SVC,
                "ListSIPSensitiveInputs",
                list,
                await self._call_headers(),
                ListSensitiveInputsResponse,
            )
        except ServerError as e:
            raise _as_sensitive_input_error(e) from None

    async def _call_headers(self) -> dict[str, str]:
        return await self._auth_header(VideoGrants(), sip=SIPGrants(call=True))

    async def _admin_headers(self) -> dict[str, str]:
        return await self._auth_header(VideoGrants(), sip=SIPGrants(admin=True))
