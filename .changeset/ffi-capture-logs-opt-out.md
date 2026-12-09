---
"livekit": minor
---

Setting `LIVEKIT_RTC_CAPTURE_LOGS=0` (or `false`) before the first `livekit.rtc` call turns off native log capture. With capture on, which stays the default, every native log record, TRACE included, crosses the FFI to be filtered in Python. Under busy ICE that can reach about 100,000 records per second and gigabytes of memory. With capture off, native logs follow `RUST_LOG` on stderr and no longer reach Python's `logging`. Without `RUST_LOG`, only errors print, so set `RUST_LOG=warn` to keep warnings.
