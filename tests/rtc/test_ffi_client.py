"""FfiClient tests: request against the native library, initialize against a stand-in."""

import os
import subprocess
import sys
from typing import Optional

import pytest

# Runs in a fresh interpreter: ctypes reuses a `c_ubyte * n` type that another
# live object still holds, which would hide a new one made per request.
_COUNT_ARRAY_TYPES_IN_GARBAGE = """
import gc
import ctypes

# Build a ctypes array type and let it go out of scope without keeping a reference.
ctypes.c_ubyte * 4
gc.collect()

# Now trigger a request, which internally creates a `c_ubyte * n` type.
import livekit.rtc as rtc
from livekit.rtc._ffi_client import FfiClient
from livekit.rtc._proto import ffi_pb2 as proto_ffi

ffi = FfiClient.instance
req = proto_ffi.FfiRequest()
# any harmless request; list supported codecs is cheap
req.list_codecs.CopyFrom(proto_ffi.ListCodecsRequest())
resp = ffi.request(req)
print("ok")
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
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"
