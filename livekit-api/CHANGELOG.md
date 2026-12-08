# Changelog

## 2.0.2

### Patch Changes

- Apply a timeout to every API request. Requests previously ignored the session timeout and waited indefinitely, so a host that accepted the connection but never answered blocked the call and prevented region failover. `LiveKitAPI(timeout=...)` now also applies when a session is supplied by the caller, giving API calls a deadline without changing the timeout of other traffic sharing that session. - [#960](https://github.com/livekit/python-sdks/pull/960) ([@xianshijing-lk](https://github.com/xianshijing-lk))
