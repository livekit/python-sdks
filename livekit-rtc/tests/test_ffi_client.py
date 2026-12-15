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

import subprocess
import sys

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


_REJECTED_REQUEST = """
import os
import sys

from livekit.rtc._ffi_client import FfiClient
from livekit.rtc._proto import ffi_pb2 as proto_ffi

req = proto_ffi.FfiRequest()
req.text_stream_close.writer_handle = 2**63  # no such handle
try:
    FfiClient.instance.request(req)
except RuntimeError as e:
    sys.stdout.write(f"{e}\\n")
sys.stdout.flush()
os._exit(0)
"""


def test_rejected_request_raises_with_its_type() -> None:
    for flags in ([], ["-O"]):
        result = subprocess.run(
            [sys.executable, *flags, "-c", _REJECTED_REQUEST],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        assert result.stdout.strip() == "FFI request 'text_stream_close' failed", flags
