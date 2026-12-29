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

"""FfiClient.request tests against the native library."""

import atexit
import subprocess
import sys
from unittest import mock

import pytest

from livekit.rtc import _ffi_client
from livekit.rtc.version import __version__

# Runs in a fresh interpreter: ctypes reuses a `c_ubyte * n` type that another
# live object still holds, which would hide a new one made per request.
_COUNT_ARRAY_TYPES_IN_GARBAGE = """
import ctypes
import gc
import os
import sys

from livekit import rtc

gc.collect()
gc.set_debug(gc.DEBUG_SAVEALL)
for _ in range(10):
    rtc.AudioProcessingModule()
gc.collect()
count = sum(isinstance(o, type(ctypes.Array)) for o in gc.garbage)
sys.stdout.write(f"{count}\\n")
sys.stdout.flush()
os._exit(0)
"""


def test_request_leaves_no_ctypes_array_type_in_garbage() -> None:
    result = subprocess.run(
        [sys.executable, "-c", _COUNT_ARRAY_TYPES_IN_GARBAGE],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "0"


@pytest.mark.parametrize(
    ("value", "expect_capture"),
    [
        (None, True),
        ("1", True),
        ("0", False),
        ("false", False),
        (" False ", False),
    ],
)
def test_capture_logs_follows_env(
    monkeypatch: pytest.MonkeyPatch, value: str | None, expect_capture: bool
) -> None:
    if value is None:
        monkeypatch.delenv("LIVEKIT_RTC_CAPTURE_LOGS", raising=False)
    else:
        monkeypatch.setenv("LIVEKIT_RTC_CAPTURE_LOGS", value)

    with (
        mock.patch.object(_ffi_client, "get_ffi_lib") as get_lib,
        mock.patch.object(atexit, "register"),
        mock.patch.object(_ffi_client.FfiClient, "_ffi_disposed", False),
    ):
        _ffi_client.FfiClient()

    get_lib.return_value.livekit_ffi_initialize.assert_called_once_with(
        _ffi_client.ffi_event_callback,
        expect_capture,
        b"python",
        __version__.encode("ascii"),
    )
