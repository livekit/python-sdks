import asyncio
import functools
import inspect
from typing import Any, Callable, Dict, Optional, Generic, TypeVar

from .log import logger

# `asyncio.iscoroutinefunction` also treats a callable tagged with this private
# sentinel as a coroutine function (cpython/Lib/asyncio/coroutines.py:30-32);
# `inspect.iscoroutinefunction` never has.
# `@asyncio.coroutine` (removed in 3.11) applied the tag, but the sentinel itself
# still exists on every version this package supports, so the check is kept on all
# of them. Read defensively: it is private and may disappear with the deprecated
# function in 3.16, and a bare attribute access would then fail at import time.
_ASYNCIO_COROUTINE_MARKER = getattr(asyncio.coroutines, "_is_coroutine", None)


def _check_async_callback(callback: Callable, method_name: str) -> None:
    # A partial is checked by what it wraps, since that is what calling it runs.
    target = callback
    while isinstance(target, functools.partial):
        target = target.func

    if (
        inspect.iscoroutinefunction(target)
        or (
            _ASYNCIO_COROUTINE_MARKER is not None
            and getattr(target, "_is_coroutine", None) is _ASYNCIO_COROUTINE_MARKER
        )
        # An instance whose class defines `async def __call__`. A class itself is left
        # alone: calling it only constructs an instance, which is synchronous.
        or (
            not inspect.isclass(target)
            and inspect.iscoroutinefunction(getattr(target, "__call__", None))
        )
    ):
        raise ValueError(
            f"Cannot register an async callback with `.{method_name}()`. Use "
            "`asyncio.create_task` within your synchronous callback instead, and keep a "
            "reference to the returned task until it finishes: the event loop only holds "
            "a weak reference, so an unreferenced task can be garbage-collected early."
        )


T_contra = TypeVar("T_contra", contravariant=True)


class EventEmitter(Generic[T_contra]):
    def __init__(self) -> None:
        """
        Initialize a new instance of EventEmitter.
        """
        # A dict keyed by callback is an insertion-ordered set: handlers run in the
        # order they were registered, so one that mutates the event still runs before
        # a peer that reads it.
        self._events: Dict[T_contra, Dict[Callable, None]] = dict()

    def emit(self, event: T_contra, *args: Any) -> None:
        """
        Trigger all callbacks associated with the given event.

        Args:
            event (T): The event to emit.
            *args: Positional arguments to pass to the callbacks.

        Example:
            Basic usage of emit:

            ```python
            emitter = EventEmitter[str]()

            def greet(name):
                print(f"Hello, {name}!")

            emitter.on('greet', greet)
            emitter.emit('greet', 'Alice')  # Output: Hello, Alice!
            ```
        """
        if event in self._events:
            callables = list(self._events[event])
            for callback in callables:
                callback_args = args
                try:
                    sig: Optional[inspect.Signature] = inspect.signature(callback)
                except (ValueError, TypeError):
                    # some builtins and C callables expose no signature
                    sig = None

                if sig is not None:
                    params = sig.parameters.values()
                    has_varargs = any(p.kind == p.VAR_POSITIONAL for p in params)
                    if not has_varargs:
                        num_params = sum(
                            1
                            for p in params
                            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                        )
                        callback_args = args[:num_params]

                    # An event carrying fewer arguments than the handler requires is a
                    # programming error in the emitter: raise it to the caller. This is
                    # checked before the call so that a TypeError raised inside the
                    # handler is not mistaken for it.
                    sig.bind(*callback_args)

                try:
                    callback(*callback_args)
                except Exception:
                    logger.exception(f"failed to emit event {event}")

    def once(self, event: T_contra, callback: Optional[Callable] = None) -> Callable:
        """
        Register a callback to be called only once when the event is emitted.

        If a callback is provided, it registers the callback directly.
        If no callback is provided, it returns a decorator for use with function definitions.

        Args:
            event (T): The event to listen for.
            callback (Callable, optional): The callback to register. Defaults to None.

        Returns:
            Callable: The registered callback or a decorator if callback is None.

        Example:
            Using once with a direct callback:

            ```python
            emitter = EventEmitter[str]()

            def greet_once(name):
                print(f"Hello once, {name}!")

            emitter.once('greet', greet_once)
            emitter.emit('greet', 'Bob')    # Output: Hello once, Bob!
            emitter.emit('greet', 'Bob')    # No output, callback was removed after first call
            ```

            Using once as a decorator:

            ```python
            emitter = EventEmitter[str]()

            @emitter.once('greet')
            def greet_once(name):
                print(f"Hello once, {name}!")

            emitter.emit('greet', 'Bob')    # Output: Hello once, Bob!
            emitter.emit('greet', 'Bob')    # No output
            ```
        """
        if callback is not None:
            _check_async_callback(callback, "once")

            def once_callback(*args: Any, **kwargs: Any) -> None:
                self.off(event, once_callback)
                callback(*args, **kwargs)

            # Only set `__wrapped__`, so `emit` trims the arguments and checks their
            # number against the user's callback. Copying `__dict__` or other attributes
            # could pick up, for example, a class's `async def __call__`.
            functools.update_wrapper(once_callback, callback, assigned=(), updated=())

            return self.on(event, once_callback)
        else:

            def decorator(callback: Callable) -> Callable:
                self.once(event, callback)
                return callback

            return decorator

    def on(self, event: T_contra, callback: Optional[Callable] = None) -> Callable:
        """
        Register a callback to be called whenever the event is emitted.

        If a callback is provided, it registers the callback directly.
        If no callback is provided, it returns a decorator for use with function definitions.

        Args:
            event (T): The event to listen for.
            callback (Callable, optional): The callback to register. Defaults to None.

        Returns:
            Callable: The registered callback or a decorator if callback is None.

        Example:
            Using on with a direct callback:

            ```python
            emitter = EventEmitter[str]()

            def greet(name):
                print(f"Hello, {name}!")

            emitter.on('greet', greet)
            emitter.emit('greet', 'Charlie')  # Output: Hello, Charlie!
            ```

            Using on as a decorator:

            ```python
            emitter = EventEmitter[str]()

            @emitter.on('greet')
            def greet(name):
                print(f"Hello, {name}!")

            emitter.emit('greet', 'Charlie')  # Output: Hello, Charlie!
            ```
        """
        if callback is not None:
            _check_async_callback(callback, "on")

            if event not in self._events:
                self._events[event] = {}
            self._events[event][callback] = None
            return callback
        else:

            def decorator(callback: Callable) -> Callable:
                self.on(event, callback)
                return callback

            return decorator

    def off(self, event: T_contra, callback: Callable) -> None:
        """
        Unregister a callback from an event.

        Args:
            event (T): The event to stop listening to.
            callback (Callable): The callback to remove.

        Example:
            Removing a callback:

            ```python
            emitter = EventEmitter[str]()

            def greet(name):
                print(f"Hello, {name}!")

            emitter.on('greet', greet)
            emitter.off('greet', greet)
            emitter.emit('greet', 'Dave')  # No output, callback was removed
            ```
        """
        if event in self._events:
            self._events[event].pop(callback, None)
