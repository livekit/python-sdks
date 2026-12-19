from __future__ import annotations

import array
import ctypes
import gc
import weakref

import pytest

from livekit import rtc
from livekit.rtc import video_frame
from livekit.rtc._proto import video_frame_pb2 as proto_video

T = proto_video.VideoBufferType


def _chroma(n: int) -> int:
    return (n + 1) // 2


# Plane sizes in bytes, in memory order, for a tightly packed frame of each format.
def _expected_planes(t: int, w: int, h: int) -> list[int]:
    cw, ch = _chroma(w), _chroma(h)
    return {
        T.I420: [w * h, cw * ch, cw * ch],
        T.I420A: [w * h, cw * ch, cw * ch, w * h],
        T.I422: [w * h, cw * h, cw * h],
        T.I444: [w * h, w * h, w * h],
        T.I010: [w * h * 2, cw * ch * 2, cw * ch * 2],
        T.NV12: [w * h, cw * ch * 2],
    }[t]


@pytest.mark.parametrize("name", ["I420", "I420A", "I422", "I444", "I010", "NV12"])
@pytest.mark.parametrize(("w", "h"), [(640, 480), (480, 640), (5, 3)])
def test_planes_are_packed_and_match_the_frame_length(name: str, w: int, h: int) -> None:
    t = getattr(T, name)
    planes = video_frame._get_plane_infos(0, t, w, h)

    assert [p.size for p in planes] == _expected_planes(t, w, h)
    offset = 0
    for plane in planes:
        assert plane.data_ptr == offset
        offset += plane.size
    assert video_frame._get_plane_length(t, w, h) == offset


@pytest.mark.parametrize("name", ["I420A", "NV12"])
def test_frame_from_the_ffi_copies_exactly_the_frame(name: str) -> None:
    # Frames received from a VideoStream are copied out of FFI memory with this length.
    t, w, h = getattr(T, name), 640, 480
    expected = sum(_expected_planes(t, w, h))
    buf = (ctypes.c_uint8 * (expected * 2))()  # room past the frame, so main over-reads safely
    owned = proto_video.OwnedVideoBuffer()
    owned.info.type, owned.info.width, owned.info.height = t, w, h
    owned.info.data_ptr = ctypes.addressof(buf)

    frame = rtc.VideoFrame._from_owned_info(owned)

    assert len(frame.data) == expected


def test_get_plane_returns_each_i422_plane() -> None:
    w, h = 4, 2
    y, u, v = b"\x01" * (w * h), b"\x02" * (_chroma(w) * h), b"\x03" * (_chroma(w) * h)
    frame = rtc.VideoFrame(w, h, T.I422, y + u + v)

    assert [bytes(frame.get_plane(i)) for i in range(3)] == [y, u, v]


@pytest.mark.parametrize("plane_nth", [-1, -3, -4, 3])
def test_get_plane_returns_none_outside_the_planes(plane_nth: int) -> None:
    frame = rtc.VideoFrame(4, 2, T.I420, bytes(8 + 2 + 2))

    assert frame.get_plane(plane_nth) is None


def test_a_plane_keeps_the_frame_buffer_alive() -> None:
    buffer = array.array("B", [1] * 8 + [2] * 2 + [3] * 2)
    buffer_ref = weakref.ref(buffer)

    plane = rtc.VideoFrame(4, 2, T.I420, memoryview(buffer)).get_plane(2)
    del buffer
    gc.collect()

    # the frame is gone; the plane is the only thing left pointing at the buffer
    assert buffer_ref() is not None
    assert plane is not None and bytes(plane) == b"\x03\x03"


def test_a_plane_of_a_bytes_frame_is_read_only() -> None:
    plane = rtc.VideoFrame(4, 2, T.I420, bytes(8 + 2 + 2)).get_plane(0)

    assert plane is not None and plane.readonly


def test_frame_from_a_read_only_numpy_buffer_can_be_captured() -> None:
    # np.frombuffer returns a read-only array, so its memoryview is read-only too.
    np = pytest.importorskip("numpy")
    w, h = 4, 2
    pixels = bytes(range(w * h * 4))
    frame = rtc.VideoFrame(w, h, T.RGBA, memoryview(np.frombuffer(pixels, dtype=np.uint8)))

    info = frame._proto_info()

    assert ctypes.string_at(info.data_ptr, len(pixels)) == pixels


@pytest.mark.parametrize(
    "name",
    ["RGBA", "ABGR", "ARGB", "BGRA", "RGB24", "I420", "I420A", "I422", "I444", "I010", "NV12"],
)
def test_frame_rejects_data_shorter_than_the_format_needs(name: str) -> None:
    t, w, h = getattr(T, name), 5, 3
    length = video_frame._get_plane_length(t, w, h)

    rtc.VideoFrame(w, h, t, bytearray(length))
    with pytest.raises(ValueError):
        rtc.VideoFrame(w, h, t, bytearray(length - 1))


def test_frame_measures_a_memoryview_in_bytes() -> None:
    w, h = 4, 3
    pixels = memoryview(bytearray(w * h * 4))

    rtc.VideoFrame(w, h, T.RGBA, pixels.cast("B", shape=[h, w, 4]))
    rtc.VideoFrame(w, h, T.RGBA, pixels.cast("I"))
    with pytest.raises(ValueError):
        rtc.VideoFrame(w, h, T.RGBA, pixels[:-4].cast("I"))


def test_frame_from_writable_3d_numpy_array_shares_memory() -> None:
    np = pytest.importorskip("numpy")
    w, h = 4, 2
    pixels = np.arange(w * h * 4, dtype=np.uint8).reshape(h, w, 4)
    frame = rtc.VideoFrame(w, h, T.RGBA, memoryview(pixels))

    info = frame._proto_info()
    assert info.data_ptr == pixels.ctypes.data
    assert ctypes.string_at(info.data_ptr, pixels.nbytes) == pixels.tobytes()


def test_frame_from_unsized_ctypes_buffer() -> None:
    pixel = ctypes.c_uint32(0x11223344)
    frame = rtc.VideoFrame(1, 1, T.RGBA, memoryview(pixel))

    info = frame._proto_info()
    assert info.data_ptr == ctypes.addressof(pixel)
    assert ctypes.string_at(info.data_ptr, 4) == bytes(pixel)
