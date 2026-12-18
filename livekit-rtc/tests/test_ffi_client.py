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

"""FfiClient tests: request against the native library, initialize against a stand-in."""

import os
import subprocess
import sys
from typing import Optional

import pytest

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


# Runs in a fresh interpreter with a stand-in library, so no FfiClient
# singleton or atexit dispose leaks into the test process.
_PRINT_CAPTURE_LOGS_ARG = """
import os
import sys
from unittest import mock

from livekit.rtc import _ffi_client

lib = mock.MagicMock()
with mock.patch.object(_ffi_client, "get_ffi_lib", return_value=lib):
    _ffi_client.FfiClient()
sys.stdout.write(f"{lib.livekit_ffi_initialize.call_args.args[1]}\\n")
sys.stdout.flush()
os._exit(0)
"""


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, "True"), ("1", "True"), ("true", "True"), ("0", "False"), (" False ", "False")],
)
def test_capture_logs_follows_env(value: Optional[str], expected: str) -> None:
    env = {k: v for k, v in os.environ.items() if k != "LIVEKIT_RTC_CAPTURE_LOGS"}
    if value is not None:
        env["LIVEKIT_RTC_CAPTURE_LOGS"] = value
    result = subprocess.run(
        [sys.executable, "-c", _PRINT_CAPTURE_LOGS_ARG],
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected


def test_request_leaves_no_ctypes_array_type_in_garbage() -> None:
    result = subprocess.run(
        [sys.executable, "-c", _COUNT_ARRAY_TYPES_IN_GARBAGE],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "0"
