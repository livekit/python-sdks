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

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from livekit.rtc import RemoteTrackPublication


@pytest.mark.parametrize("enabled", [False, True])
def test_set_enabled_sends_publication_request(enabled: bool) -> None:
    publication = object.__new__(RemoteTrackPublication)
    publication._ffi_handle = SimpleNamespace(handle=123)  # type: ignore[assignment]
    publication._subscribed = True

    with patch("livekit.rtc.track_publication.FfiClient") as ffi:
        publication.set_enabled(enabled)

    ffi.instance.request.assert_called_once()
    request = ffi.instance.request.call_args.args[0]
    assert request.WhichOneof("message") == "enable_remote_track_publication"
    assert request.enable_remote_track_publication.track_publication_handle == 123
    assert request.enable_remote_track_publication.enabled is enabled
    assert publication.subscribed
