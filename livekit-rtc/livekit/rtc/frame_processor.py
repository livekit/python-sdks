from abc import ABC, abstractmethod
from typing import Generic, TypeVar, Union
from .audio_frame import AudioFrame
from .video_frame import VideoFrame


T = TypeVar("T", bound=Union[AudioFrame, VideoFrame])


class FrameProcessor(Generic[T], ABC):
    @property
    @abstractmethod
    def enabled(self) -> bool: ...

    @enabled.setter
    @abstractmethod
    def enabled(self, value: bool) -> None: ...

    @property
    def process_in_thread(self) -> bool:
        """Whether `AudioStream` should call `_process` on a worker thread.

        By default `_process` runs on the event loop, which it blocks until it returns.
        Override this to return True when `_process` is expensive and releases the GIL, for
        example when it runs a native model. Frames are still processed one at a time and
        in order, but `_process` can then run at the same time as the other methods, which
        are called on the event loop.
        """
        return False

    def _on_stream_info_updated(
        self,
        *,
        room_name: str,
        participant_identity: str,
        publication_sid: str,
    ) -> None: ...

    def _on_stream_info_cleared(self) -> None: ...

    def _on_credentials_updated(self, *, token: str, url: str) -> None: ...

    def _on_credentials_cleared(self) -> None: ...

    @abstractmethod
    def _process(self, frame: T) -> T: ...

    @abstractmethod
    def _close(self) -> None: ...
