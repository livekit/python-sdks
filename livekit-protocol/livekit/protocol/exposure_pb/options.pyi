from google.protobuf import descriptor_pb2 as _descriptor_pb2
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from typing import ClassVar as _ClassVar

DESCRIPTOR: _descriptor.FileDescriptor

class Hide(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    HIDE_UNSPECIFIED: _ClassVar[Hide]
    HIDE_AGENT_TOOLS: _ClassVar[Hide]
    HIDE_AGENT_TOOLS_AND_API: _ClassVar[Hide]
HIDE_UNSPECIFIED: Hide
HIDE_AGENT_TOOLS: Hide
HIDE_AGENT_TOOLS_AND_API: Hide
HIDE_FIELD_NUMBER: int
hide: _descriptor.FieldDescriptor
