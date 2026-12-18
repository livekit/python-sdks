---
"livekit": patch
---

`EventEmitter.emit()` now logs a `TypeError` raised inside a handler and goes on to the next handler, as it already did for every other exception. Before, such a `TypeError` left `emit()`, so the remaining handlers did not run and the code that emitted the event was interrupted. An event that carries fewer arguments than a handler requires still raises `TypeError`. A `.once()` handler now gets the same argument trimming and argument-count check as an `.on()` handler.
