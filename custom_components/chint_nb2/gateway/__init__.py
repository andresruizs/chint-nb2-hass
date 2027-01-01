"""Client for the MQTT protocol of CHINT SMG open protocol gateways.

This package must not import Home Assistant, so it can become a standalone library.
"""

from .client import GatewayClient, serial_from_topic
from .const import (
    BREAKER_POINTS,
    DISCOVERY_TOPIC,
    EVENT_VALUES,
    MODELS_WITH_MOBILE,
    ChangeCause,
    Command,
    EventCause,
    Fault,
    GatewayPoint,
    NetworkMode,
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
from .models import (
    TRIP_CAUSES,
    Breaker,
    DeviceUpdate,
    ModelInfo,
    PointValue,
    parse_model,
)
from .schedule import MAX_RULES_PER_BREAKER, Rule, Schedule, plan_rules, runs_near

__all__ = [
    "BREAKER_POINTS",
    "DISCOVERY_TOPIC",
    "EVENT_VALUES",
    "MAX_RULES_PER_BREAKER",
    "MODELS_WITH_MOBILE",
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
    "ModelInfo",
    "NetworkMode",
    "Point",
    "PointValue",
    "Rule",
    "Schedule",
    "parse_model",
    "plan_rules",
    "runs_near",
    "serial_from_topic",
]
