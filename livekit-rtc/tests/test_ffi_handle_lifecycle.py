# Copyright 2026 LiveKit, Inc.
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

from __future__ import annotations

import subprocess
import sys

import pytest

from livekit.rtc._ffi_client import FfiClient, FfiHandle


# livekit-ffi can abort a process during interpreter shutdown: a tokio worker panics
# on its way out, where the panic cannot unwind (#833). It is about 0.5-1% of runs on
# Linux and unrelated to the Python handle bookkeeping these subprocesses check.
# Until the runtime shuts down cleanly, a subprocess that died that way still shows
# the failure this test is after (a failed assertion, or an error the interpreter
# reports at exit), so only that specific abort is tolerated.
_KNOWN_SHUTDOWN_ABORT = "thread caused non-unwinding panic"


def _aborted_by_known_shutdown_panic(result: subprocess.CompletedProcess[str]) -> bool:
    return result.returncode == -6 and _KNOWN_SHUTDOWN_ABORT in result.stderr


def test_active_runtime_invalid_handle_asserts() -> None:
    FfiClient.instance
    with pytest.raises(AssertionError):
        FfiHandle(999999).dispose()


# Runs in a fresh interpreter: FfiClient._dispose() tears down the process-wide
# FFI runtime, and every later test in the same pytest process would then wait
# forever for FFI callbacks that never arrive.
_DISPOSE_MARKS_LIVE_HANDLES_CONSUMED = """
import gc

from livekit.rtc._ffi_client import FfiClient, FfiHandle
from livekit.rtc._proto import audio_frame_pb2, ffi_pb2

req = ffi_pb2.FfiRequest()
req.new_audio_source.type = audio_frame_pb2.AUDIO_SOURCE_NATIVE
req.new_audio_source.sample_rate = 48000
req.new_audio_source.num_channels = 1
req.new_audio_source.queue_size_ms = 100
resp = FfiClient.instance.request(req)
handle_id = resp.new_audio_source.source.handle.id
assert handle_id != 0

handle = FfiHandle(handle_id)
assert not handle.disposed

# Global dispose marks all live handles consumed and sets _ffi_disposed
FfiClient.instance._dispose()
assert handle.disposed

# Explicit dispose or __del__ after global dispose should be a no-op and not assert
handle.dispose()
handle.__del__()

# Newly instantiated handle after global dispose also safely no-ops without assert
late_handle = FfiHandle(12345)
late_handle.dispose()

del handle
del late_handle
gc.collect()
print("ok")
"""


def test_live_handles_marked_consumed_and_no_assert_after_dispose() -> None:
    result = subprocess.run(
        [sys.executable, "-c", _DISPOSE_MARKS_LIVE_HANDLES_CONSUMED],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0 or _aborted_by_known_shutdown_panic(result), result.stderr
    assert result.stdout.strip() == "ok"
    assert "AssertionError" not in result.stderr
    assert "Exception ignored" not in result.stderr


def test_subprocess_exit_with_undisposed_handle_has_no_assertion_error() -> None:
    code = """
import sys
from livekit.rtc._proto import audio_frame_pb2, ffi_pb2
from livekit.rtc._ffi_client import FfiClient, FfiHandle

req = ffi_pb2.FfiRequest()
req.new_audio_source.type = audio_frame_pb2.AUDIO_SOURCE_NATIVE
req.new_audio_source.sample_rate = 48000
req.new_audio_source.num_channels = 1
req.new_audio_source.queue_size_ms = 100
resp = FfiClient.instance.request(req)
handle_id = resp.new_audio_source.source.handle.id
# Leave handle alive at process shutdown
global_handle = FfiHandle(handle_id)
sys.exit(0)
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0 or _aborted_by_known_shutdown_panic(result), result.stderr
    assert "AssertionError" not in result.stderr
    assert "Exception ignored" not in result.stderr
