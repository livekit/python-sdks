import numpy as np
import pytest

from livekit.rtc.utils import sine_wave_generator


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("duration", "sizes"),
    [(0.025, [200]), (0.2, [800, 800]), (0.25, [800, 800, 400])],
)
async def test_sine_wave_generator_preserves_duration(duration: float, sizes: list[int]) -> None:
    # 443 Hz does not complete a whole number of cycles per 100 ms block.
    frames = [frame async for frame in sine_wave_generator(443, duration, 8000)]
    assert [frame.samples_per_channel for frame in frames] == sizes

    samples = np.concatenate([np.frombuffer(frame.data, dtype=np.int16) for frame in frames])
    t = np.arange(sum(sizes)) / 8000
    expected = 0.3 * np.sin(2 * np.pi * 443 * t) * 32767
    np.testing.assert_allclose(samples, expected, atol=1)
