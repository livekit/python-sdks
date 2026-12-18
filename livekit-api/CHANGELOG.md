# Changelog

## 2.1.0

### Minor Changes

- Add sensitive input: `SipService.start_sip_sensitive_input`, `stop_sip_sensitive_input` and `list_sip_sensitive_inputs`, the matching `ConnectorService` methods, `SensitiveInputServerError` with its `reason`, and the `VideoGrants.can_receive_sensitive_data` grant. - [#989](https://github.com/livekit/python-sdks/pull/989) ([@alexfish8](https://github.com/alexfish8))

### Patch Changes

- Apply a timeout to every API request. Requests previously ignored the session timeout and waited indefinitely, so a host that accepted the connection but never answered blocked the call and prevented region failover. `LiveKitAPI(timeout=...)` now also applies when a session is supplied by the caller, giving API calls a deadline without changing the timeout of other traffic sharing that session. - [#960](https://github.com/livekit/python-sdks/pull/960) ([@xianshijing-lk](https://github.com/xianshijing-lk))
- Keep the base path of the server URL when a failed request is retried against the same host. - [#939](https://github.com/livekit/python-sdks/pull/939) ([@ANDROIDHASSAN](https://github.com/ANDROIDHASSAN))
- Use the default ringing window for zero or negative SIP ringing timeouts when dialing or transferring a call. - [#978](https://github.com/livekit/python-sdks/pull/978) ([@Daniel-Kim-Grata](https://github.com/Daniel-Kim-Grata))
- Preserve fractional SIP ringing durations when calculating the HTTP timeout for dialing and transfers. - [#966](https://github.com/livekit/python-sdks/pull/966) ([@Daniel-Kim-Grata](https://github.com/Daniel-Kim-Grata))
- Keep `ListUpdate.clear` in the SIP `update_*_fields` helpers, so `ListUpdate(clear=True)` clears the list instead of failing the update. - [#863](https://github.com/livekit/python-sdks/pull/863) ([@ANDROIDHASSAN](https://github.com/ANDROIDHASSAN))
- Updated dependencies: livekit-protocol@2.1.0
