# Copyright 2023 LiveKit, Inc.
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

"""LiveKit SDK for Python
`pip install livekit`

See https://docs.livekit.io/home/client/connect/#installing-the-livekit-sdk for more information.
"""

from ._proto import stats_pb2 as stats
from ._proto.e2ee_pb2 import EncryptionState, EncryptionType, KeyDerivationFunction
from ._proto.participant_pb2 import (
    ParticipantKind,
    ParticipantKindDetail,
    ParticipantState,
    DisconnectReason,
)
from ._proto.room_pb2 import (
    ConnectionState,
    ContinualGatheringPolicy,
    DataPacketKind,
    FecProtection,
    FecProtectionLevel,
    FecProtectionMode,
    IceServer,
    IceTransportType,
    SimulateScenarioKind,
    TrackPublishOptions,
    VideoEncoding,
    VideoEncoderBackend,
)
from ._proto.track_pb2 import (
    FrameMetadataFeature,
    StreamState,
    TrackKind,
    TrackSource,
    ParticipantTrackPermission,
)
from ._proto.video_frame_pb2 import (
    EncodedFrameType,
    FrameMetadata,
    VideoBufferType,
    VideoCodec,
    VideoRotation,
)
from ._proto.track_publication_pb2 import VideoQuality
from .audio_frame import AudioFrame
from .audio_source import AudioSource
from .audio_stream import AudioFrameEvent, AudioStream, NoiseCancellationOptions
from .audio_filter import AudioFilter
from .e2ee import (
    E2EEManager,
    E2EEOptions,
    FrameCryptor,
    KeyProvider,
    KeyProviderOptions,
)
from .participant import (
    ConnectionQuality,
    DegradationPreference,
    LocalParticipant,
    Participant,
    RemoteParticipant,
)
from .room import (
    ConnectError,
    DataPacket,
    DataStreamOptions,
    Room,
    RoomOptions,
    RtcConfiguration,
    SipDTMF,
    RtcStats,
)
from .track import (
    AudioTrack,
    LocalAudioTrack,
    LocalTrack,
    LocalVideoTrack,
    RemoteAudioTrack,
    RemoteTrack,
    RemoteVideoTrack,
    Track,
    VideoTrack,
)
from .event_emitter import EventEmitter
from .track_publication import (
    LocalTrackPublication,
    RemoteTrackPublication,
    TrackPublication,
)
from .transcription import Transcription, TranscriptionSegment
from .version import __version__
from .video_frame import (
    VideoFrame,
)
from .encoded_video import (
    EncodedVideoFrame,
    EncodedVideoSource,
    EncodedVideoSourceFeedback,
    EncodedRateControl,
)
from .video_source import VideoSource
from .video_stream import VideoFrameEvent, VideoStream
from .audio_resampler import AudioResampler, AudioResamplerQuality
from .audio_mixer import AudioMixer
from .apm import AudioProcessingModule
from .platform_audio import (
    PlatformAudio,
    PlatformAudioSource,
    PlatformAudioOptions,
    PlatformAudioError,
    AudioDeviceInfo,
)

try:
    from .media_devices import MediaDevices as MediaDevices

    _HAS_MEDIA_DEVICES = True
except Exception:  # pragma: no cover - optional dependency (sounddevice)
    _HAS_MEDIA_DEVICES = False
from .utils import combine_audio_frames
from .rpc import RpcCallInfo, RpcError, RpcInterceptor, RpcInvocationData
from .synchronizer import AVSynchronizer
from .data_stream import (
    TextStreamInfo,
    ByteStreamInfo,
    TextStreamReader,
    TextStreamWriter,
    ByteStreamWriter,
    ByteStreamReader,
    StreamError,
)
from .data_track import (
    LocalDataTrack,
    RemoteDataTrack,
    DataTrackStream,
    DataTrackFrame,
    DataTrackInfo,
    PushFrameError,
    SubscribeDataTrackError,
)
from .frame_processor import FrameProcessor

__all__ = [
    "EncodedFrameType",
    "EncodedVideoFrame",
    "EncodedVideoSource",
    "EncodedVideoSourceFeedback",
    "EncodedRateControl",
    "VideoEncoderBackend",
    "ConnectionQuality",
    "ConnectionState",
    "DataPacketKind",
    "DegradationPreference",
    "TrackPublishOptions",
    "FecProtection",
    "FecProtectionLevel",
    "FecProtectionMode",
    "IceTransportType",
    "ContinualGatheringPolicy",
    "IceServer",
    "EncryptionType",
    "EncryptionState",
    "KeyDerivationFunction",
    "StreamState",
    "TrackKind",
    "TrackSource",
    "FrameMetadataFeature",
    "ParticipantTrackPermission",
    "VideoBufferType",
    "VideoRotation",
    "FrameMetadata",
    "stats",
    "AudioFrame",
    "AudioSource",
    "AudioStream",
    "NoiseCancellationOptions",
    "AudioFilter",
    "AudioFrameEvent",
    "LocalParticipant",
    "Participant",
    "ParticipantKind",
    "ParticipantKindDetail",
    "ParticipantState",
    "DisconnectReason",
    "RemoteParticipant",
    "ConnectError",
    "Room",
    "RoomOptions",
    "DataStreamOptions",
    "RtcConfiguration",
    "SimulateScenarioKind",
    "SipDTMF",
    "RtcStats",
    "DataPacket",
    "LocalAudioTrack",
    "LocalVideoTrack",
    "RemoteAudioTrack",
    "RemoteVideoTrack",
    "Track",
    "LocalTrack",
    "RemoteTrack",
    "AudioTrack",
    "VideoTrack",
    "E2EEManager",
    "E2EEOptions",
    "KeyProviderOptions",
    "KeyProvider",
    "FrameCryptor",
    "LocalTrackPublication",
    "RemoteTrackPublication",
    "TrackPublication",
    "Transcription",
    "TranscriptionSegment",
    "VideoCodec",
    "VideoEncoding",
    "VideoQuality",
    "VideoFrame",
    "VideoFrameEvent",
    "VideoSource",
    "VideoStream",
    "AudioMixer",
    "AudioResampler",
    "AudioResamplerQuality",
    "RpcError",
    "RpcInvocationData",
    "RpcCallInfo",
    "RpcInterceptor",
    "EventEmitter",
    "combine_audio_frames",
    "AVSynchronizer",
    "TextStreamInfo",
    "ByteStreamInfo",
    "TextStreamReader",
    "TextStreamWriter",
    "ByteStreamReader",
    "ByteStreamWriter",
    "StreamError",
    "AudioProcessingModule",
    "PlatformAudio",
    "PlatformAudioSource",
    "PlatformAudioOptions",
    "PlatformAudioError",
    "AudioDeviceInfo",
    "FrameProcessor",
    "LocalDataTrack",
    "RemoteDataTrack",
    "DataTrackStream",
    "DataTrackFrame",
    "DataTrackInfo",
    "PushFrameError",
    "SubscribeDataTrackError",
    "__version__",
]

# add MediaDevices if available
if _HAS_MEDIA_DEVICES:
    __all__.append("MediaDevices")
