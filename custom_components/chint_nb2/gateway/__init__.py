"""Client for the MQTT protocol of CHINT SMG open protocol gateways.

This package must not import Home Assistant, so it can become a standalone library.
"""

from .client import GatewayClient, serial_from_topic
from .const import (
    BREAKER_POINTS,
    DISCOVERY_TOPIC,
    ChangeCause,
    Command,
    EventCause,
    Fault,
    GatewayPoint,
    Point,
)
from .exceptions import (
    BreakerOfflineError,
    CommandCancelledError,
    CommandRejectedError,
    GatewayConnectionError,
    GatewayError,
    GatewayTimeoutError,
)
from .models import TRIP_CAUSES, Breaker, DeviceUpdate, PointValue

__all__ = [
    "BREAKER_POINTS",
    "DISCOVERY_TOPIC",
    "TRIP_CAUSES",
    "Breaker",
    "BreakerOfflineError",
    "ChangeCause",
    "Command",
    "CommandCancelledError",
    "CommandRejectedError",
    "DeviceUpdate",
    "EventCause",
    "Fault",
    "GatewayClient",
    "GatewayConnectionError",
    "GatewayError",
    "GatewayPoint",
    "GatewayTimeoutError",
    "Point",
    "PointValue",
    "serial_from_topic",
]
