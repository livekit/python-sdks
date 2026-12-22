import asyncio
import functools
import inspect
from typing import Any, Callable, Dict, Generic, NamedTuple, Optional, TypeVar

from .log import logger


class _OnceCallbackTarget(NamedTuple):
    callback: Callable


def _wrapper_accepts(callback: Callable, args: tuple[Any, ...]) -> bool:
    # A decorator may supply arguments that appear in the wrapped signature.
    try:
        sig = inspect.signature(callback, follow_wrapped=False)
    except (TypeError, ValueError):
        # Opaque wrappers such as lru_cache can wrap another decorator.
        wrapped = getattr(callback, "__wrapped__", None)
        return wrapped is not None and _wrapper_accepts(wrapped, args)

    try:
        sig.bind(*args)
    except TypeError:
        return False
    return True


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
                try:
                    # once() registers a variadic wrapper around the user's callback.
                    target = callback
                    sig = inspect.signature(callback)
                    once_target = (
                        getattr(callback, "_once_callback", None)
                        if inspect.isfunction(callback)
                        else None
                    )
                    if isinstance(once_target, _OnceCallbackTarget):
                        try:
                            sig = inspect.signature(once_target.callback)
                            target = once_target.callback
                        except (TypeError, ValueError):
                            pass  # Use the wrapper signature if the target has none.

                    params = sig.parameters.values()

                    has_varargs = any(p.kind == p.VAR_POSITIONAL for p in params)
                    if has_varargs:
                        callback_args = args
                    else:
                        positional_params = [
                            p
                            for p in params
                            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                        ]
                        num_params = len(positional_params)
                        num_args = min(len(args), num_params)
                        callback_args = args[:num_args]

                    try:
                        sig.bind(*callback_args)
                    except TypeError:
                        if not _wrapper_accepts(target, callback_args):
                            raise

                    try:
                        callback(*callback_args)
                    except Exception:
                        logger.exception(f"failed to emit event {event}")
                except TypeError:
                    raise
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

            setattr(once_callback, "_once_callback", _OnceCallbackTarget(callback))  # noqa: B010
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
