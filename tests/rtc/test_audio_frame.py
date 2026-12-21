from __future__ import annotations

import array
import ctypes
import io
import types
import wave

import pytest

from livekit import rtc


def _frame(samples: list[int], samples_per_channel: int, num_channels: int = 1) -> rtc.AudioFrame:
    return rtc.AudioFrame(
        array.array("h", samples).tobytes(), 16000, num_channels, samples_per_channel
    )


def test_data_holds_only_the_frame_samples() -> None:
    # the buffer may be larger than the frame; the samples past it are not part of the frame
    frame = _frame([1, 2, 3, 4, 99, 99], samples_per_channel=2, num_channels=2)

    assert list(frame.data) == [1, 2, 3, 4]


def test_a_trailing_odd_byte_is_not_part_of_the_frame() -> None:
    frame = rtc.AudioFrame(bytes([1, 0, 2, 0, 99]), 16000, 1, 2)

    assert list(frame.data) == [1, 2]


def test_combine_audio_frames_keeps_every_frame_sample() -> None:
    combined = rtc.combine_audio_frames([_frame([1, 2, 99, 99], 2), _frame([3, 4], 2)])

    assert combined.samples_per_channel == 4
    assert list(combined.data) == [1, 2, 3, 4]


def test_to_wav_bytes_writes_only_the_frame_samples() -> None:
    frame = _frame([1, 2, 99, 99], samples_per_channel=2)

    with wave.open(io.BytesIO(frame.to_wav_bytes())) as wav:
        assert wav.getnframes() == 2
        assert array.array("h", wav.readframes(wav.getnframes())).tolist() == [1, 2]


def test_frame_over_a_larger_bytearray_shares_its_memory() -> None:
    # AudioProcessingModule processes frames in place, so the frame must not copy the buffer
    buffer = bytearray(array.array("h", [1, 2, 99, 99]).tobytes())
    frame = rtc.AudioFrame(buffer, 16000, 1, 2)

    frame.data[0] = 7
    assert array.array("h", bytes(buffer[:2])).tolist() == [7]


@pytest.mark.parametrize("method", ["process_stream", "process_reverse_stream"])
def test_apm_sends_only_the_frame_bytes(monkeypatch: pytest.MonkeyPatch, method: str) -> None:
    from livekit.rtc import apm as apm_module

    requests = []

    class _FakeClient:
        def request(self, req):  # type: ignore[no-untyped-def]
            requests.append(req)
            return apm_module.proto_ffi.FfiResponse()

    monkeypatch.setattr(apm_module, "FfiClient", types.SimpleNamespace(instance=_FakeClient()))
    module = object.__new__(apm_module.AudioProcessingModule)
    module._ffi_handle = types.SimpleNamespace(handle=1)  # type: ignore[assignment]

    # a 10 ms mono frame at 16 kHz over a buffer with 40 extra samples
    getattr(module, method)(rtc.AudioFrame(bytearray(400), 16000, 1, 160))

    sent = getattr(requests[0], "apm_" + method)
    assert sent.size == 320


def test_serialized_frame_holds_only_the_frame_samples() -> None:
    pydantic = pytest.importorskip("pydantic")
    adapter = pydantic.TypeAdapter(rtc.AudioFrame)

    data = adapter.dump_python(_frame([1, 2, 99, 99], samples_per_channel=2))

    assert list(adapter.validate_python(data).data) == [1, 2]


def test_frame_from_a_read_only_numpy_buffer_can_be_captured() -> None:
    # np.frombuffer returns a read-only array, so its memoryview is read-only too.
    np = pytest.importorskip("numpy")
    samples = bytes(range(8))
    frame = rtc.AudioFrame(memoryview(np.frombuffer(samples, dtype=np.uint8)), 48000, 1, 4)

    info = frame._proto_info()

    assert ctypes.string_at(info.data_ptr, len(samples)) == samples


def test_frame_from_writable_int16_buffers_shares_memory() -> None:
    arr = array.array("h", [1, 2, 3, 4])
    frame = rtc.AudioFrame(memoryview(arr), 16000, 1, 4)
    frame.data[0] = 42
    assert arr[0] == 42

    np = pytest.importorskip("numpy")
    np_samples = np.array([10, 20, 30, 40], dtype=np.int16)
    np_frame = rtc.AudioFrame(memoryview(np_samples), 16000, 1, 4)
    np_frame.data[1] = 99
    assert np_samples[1] == 99
    assert np_frame._proto_info().data_ptr == np_samples.ctypes.data


def test_frame_from_unsized_zero_dim_numpy_buffer() -> None:
    np = pytest.importorskip("numpy")
    sample = np.array(1234, dtype=np.int16)
    frame = rtc.AudioFrame(memoryview(sample), 16000, 1, 1)

    assert list(frame.data) == [1234]
    assert frame._proto_info().data_ptr == sample.ctypes.data


def test_frame_from_sliced_array_with_nbytes_equal_to_len() -> None:
    # 4 int16 elements = 8 bytes; a 2-element slice has nbytes == 4 == len(arr)
    arr = array.array("h", [10, 20, 30, 40])
    frame = rtc.AudioFrame(memoryview(arr)[2:4], 16000, 1, 2)

    assert isinstance(frame._data, bytearray)
    assert list(frame.data) == [30, 40]
    info = frame._proto_info()
    assert array.array("h", ctypes.string_at(info.data_ptr, 4)).tolist() == [30, 40]
