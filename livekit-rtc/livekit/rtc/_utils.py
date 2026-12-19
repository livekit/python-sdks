# Copyright 2023 LiveKit, Inc.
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

import asyncio
import logging
from collections import deque
import ctypes
import random
from typing import Any, Callable, Generator, Generic, List, TypeVar, Union

logger = logging.getLogger("livekit")


class classproperty(object):
    def __init__(self, f: Callable[..., Any]) -> None:
        self.f: Any = classmethod(f)

    def __get__(self, *a: Any) -> Any:
        return self.f.__get__(*a)()


def task_done_logger(task: asyncio.Task) -> None:
    if task.cancelled():
        logger.info("task cancelled: %s", task)
        return

    if task.exception():
        logger.error("task exception: %s", task, exc_info=task.exception())
        return


def _ensure_compatible_buffer(
    data: Union[bytes, bytearray, memoryview],
) -> Union[bytes, bytearray, memoryview]:
    """Validate and normalize a buffer for FFI use.

    Sliced memoryviews are materialized because get_address cannot
    reliably resolve their offset for all buffer types. So are read-only
    memoryviews of anything but bytes or bytearray (e.g. a read-only numpy
    array), whose address get_address cannot take.
    """
    if isinstance(data, memoryview):
        if not data.contiguous:
            raise ValueError("memoryview must be contiguous")
        if data.obj is None:
            return bytearray(data) if not data.readonly else bytes(data)
        with memoryview(data.obj) as owner:
            owner_nbytes = owner.nbytes
        if data.nbytes != owner_nbytes:
            return bytearray(data) if not data.readonly else bytes(data)
        if data.readonly and not isinstance(data.obj, (bytes, bytearray)):
            return bytes(data)
    elif not isinstance(data, (bytes, bytearray)):
        raise TypeError(f"expected bytes, bytearray, or memoryview, got {type(data)}")
    return data


def get_address(data: Union[bytes, bytearray, memoryview]) -> int:
    if isinstance(data, memoryview):
        if not data.readonly:
            return ctypes.addressof(ctypes.c_char.from_buffer(data))
        data = data.obj  # type: ignore[assignment]
    if isinstance(data, bytearray):
        return ctypes.addressof(ctypes.c_char.from_buffer(data))
    if isinstance(data, bytes):
        addr = ctypes.cast(ctypes.c_char_p(data), ctypes.c_void_p).value
        assert addr is not None
        return addr
    raise TypeError(f"expected bytes, bytearray, or memoryview, got {type(data)}")


T = TypeVar("T")


class RingQueue(Generic[T]):
    def __init__(self, capacity: int = 0) -> None:
        self._capacity = capacity
        self._queue: deque[T] = deque()
        self._event = asyncio.Event()

    def put(self, item: T) -> None:
        if item is not None and self._capacity > 0:
            while len(self._queue) >= self._capacity:
                self._queue.popleft()
        self._queue.append(item)
        self._event.set()

    async def get(self) -> T:
        while len(self._queue) == 0:
            await self._event.wait()
        self._event.clear()
        return self._queue.popleft()

    def empty(self) -> bool:
        return not self._queue


class Queue(asyncio.Queue[T]):
    """asyncio.Queue with utility functions."""

    def __init__(self, maxsize: int = 0) -> None:
        super().__init__(maxsize)

    async def wait_for(self, fnc: Callable[[T], bool]) -> T:
        """Wait for an event that matches the given function.
        The previous events are discarded.
        """

        while True:
            event = await self.get()
            if fnc(event):
                # task_done must be manually called for the returned item
                return event

            self.task_done()

    def release(self) -> None:
        """Mark every unfinished item as done.

        Lets a ``join()`` that is already waiting on this queue return once there
        is no consumer left for it.
        """
        while True:
            try:
                self.task_done()
            except ValueError:
                # task_done() raises once every item is accounted for
                return


class BroadcastQueue(Generic[T]):
    """Queue with multiple subscribers."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._subscribers: List[Queue[T]] = []

    def len_subscribers(self) -> int:
        return len(self._subscribers)

    def put_nowait(self, item: T) -> None:
        for queue in self._subscribers:
            queue.put_nowait(item)

    def subscribe(self) -> Queue[T]:
        queue = Queue[T]()
        self._subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: Queue[T]) -> None:
        self._subscribers.remove(queue)
        # A join() may already hold this queue. Events that are still queued, or that
        # the subscriber took but never finished, have no consumer anymore, so
        # release them instead of leaving the joiner waiting forever.
        queue.release()

    async def join(self) -> None:
        async with self._lock:
            subs = self._subscribers.copy()
            for queue in subs:
                await queue.join()


_base62_characters = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"


def generate_random_base62(length: int = 12) -> str:
    """
    Generate a random base62 encoded string of a specified length.

    :param length: The desired length of the base62 encoded string.
    :return: A base62 encoded string.
    """
    global _base62_characters
    return "".join(random.choice(_base62_characters) for _ in range(length))


# adapted from https://stackoverflow.com/a/6043797
def split_utf8(s: str, n: int) -> Generator[bytes, None, None]:
    """Split UTF-8 s into chunks of maximum length n."""
    encoded = s.encode()
    while len(encoded) > n:
        k = n
        while (encoded[k] & 0xC0) == 0x80:
            k -= 1
        yield encoded[:k]
        encoded = encoded[k:]
    yield encoded
