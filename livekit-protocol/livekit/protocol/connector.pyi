from . import connector_whatsapp as _connector_whatsapp
from . import connector_twilio as _connector_twilio
from . import models as _models
from .logger_pb import options as _options_pb2
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Optional as _Optional

DESCRIPTOR: _descriptor.FileDescriptor

class ConnectorType(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    Unspecified: _ClassVar[ConnectorType]
    WhatsApp: _ClassVar[ConnectorType]
    Twilio: _ClassVar[ConnectorType]
Unspecified: ConnectorType
WhatsApp: ConnectorType
Twilio: ConnectorType

class StartConnectorSensitiveInputRequest(_message.Message):
    __slots__ = ("whatsapp_call_id", "twilio_call_id")
    WHATSAPP_CALL_ID_FIELD_NUMBER: _ClassVar[int]
    TWILIO_CALL_ID_FIELD_NUMBER: _ClassVar[int]
    whatsapp_call_id: str
    twilio_call_id: str
    def __init__(self, whatsapp_call_id: _Optional[str] = ..., twilio_call_id: _Optional[str] = ...) -> None: ...

class StopConnectorSensitiveInputRequest(_message.Message):
    __slots__ = ("whatsapp_call_id", "twilio_call_id", "sensitive_input_id")
    WHATSAPP_CALL_ID_FIELD_NUMBER: _ClassVar[int]
    TWILIO_CALL_ID_FIELD_NUMBER: _ClassVar[int]
    SENSITIVE_INPUT_ID_FIELD_NUMBER: _ClassVar[int]
    whatsapp_call_id: str
    twilio_call_id: str
    sensitive_input_id: str
    def __init__(self, whatsapp_call_id: _Optional[str] = ..., twilio_call_id: _Optional[str] = ..., sensitive_input_id: _Optional[str] = ...) -> None: ...

class ListConnectorSensitiveInputsRequest(_message.Message):
    __slots__ = ("whatsapp_call_id", "twilio_call_id")
    WHATSAPP_CALL_ID_FIELD_NUMBER: _ClassVar[int]
    TWILIO_CALL_ID_FIELD_NUMBER: _ClassVar[int]
    whatsapp_call_id: str
    twilio_call_id: str
    def __init__(self, whatsapp_call_id: _Optional[str] = ..., twilio_call_id: _Optional[str] = ...) -> None: ...
