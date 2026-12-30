"""Constants of the SMG open protocol (MQTT communication table V1.9)."""

from enum import IntEnum, StrEnum
from typing import Final

TOPIC_PREFIX: Final = "dev/gw"
DISCOVERY_TOPIC: Final = f"{TOPIC_PREFIX}/+/point/report"

# The gateway has little memory: keep each request, and so each answer, small.
MAX_POINTS_PER_REQUEST: Final = 20
MAX_DEVICES_PER_REQUEST: Final = 8


class Point(StrEnum):
    """Data points of an NB2 in the embedded point table (default.chintm)."""

    FAULT = "error"
    SWITCH = "swStat"
    VOLTAGE_LOCK = "VErrorLock"
    REMOTE_LOCK = "RemoteLock"
    MANUAL_MODE = "model"
    CHANGE_CAUSE = "ChangeR"
    CHANGE_TIME = "ChangeT"
    CURRENT_A = "Ia"
    CURRENT_B = "Ib"
    CURRENT_C = "Ic"
    VOLTAGE_A = "Ua"
    VOLTAGE_B = "Ub"
    VOLTAGE_C = "Uc"
    POWER_FACTOR = "PFt"
    FREQUENCY = "Fre"
    LEAKAGE_CURRENT = "Id"
    ACTIVE_POWER_A = "Pa"
    ACTIVE_POWER_B = "Pb"
    ACTIVE_POWER_C = "Pc"
    ACTIVE_POWER = "Pt"
    ACTIVE_ENERGY = "elec"
    REACTIVE_ENERGY = "Relec"
    REACTIVE_POWER = "Qt"
    APPARENT_POWER = "St"
    POWER_FACTOR_A = "PFa"
    POWER_FACTOR_B = "PFb"
    POWER_FACTOR_C = "PFc"
    CHIP_TEMPERATURE = "TempChip"
    EVENT_CAUSE = "EventR"
    EVENT_TIME = "EventT"
    OPERATIONS = "Life"
    LEAKAGE_TRIPS = "LeakLife"

    # Write only
    CONTROL = "Ctrl"
    SYNC_TIME = "CaliTime"


BREAKER_POINTS: Final[tuple[Point, ...]] = tuple(
    point for point in Point if point not in (Point.CONTROL, Point.SYNC_TIME)
)


# Factor column of the point table, for the points where it is not 1.
SCALE_FACTORS: Final[dict[str, float]] = {
    **dict.fromkeys((Point.CURRENT_A, Point.CURRENT_B, Point.CURRENT_C), 0.001),
    **dict.fromkeys(
        (
            Point.VOLTAGE_A,
            Point.VOLTAGE_B,
            Point.VOLTAGE_C,
            Point.FREQUENCY,
            Point.POWER_FACTOR,
            Point.POWER_FACTOR_A,
            Point.POWER_FACTOR_B,
            Point.POWER_FACTOR_C,
        ),
        0.01,
    ),
    **dict.fromkeys(
        (
            Point.ACTIVE_POWER,
            Point.ACTIVE_POWER_A,
            Point.ACTIVE_POWER_B,
            Point.ACTIVE_POWER_C,
            Point.REACTIVE_POWER,
            Point.APPARENT_POWER,
        ),
        0.1,
    ),
}


class GatewayPoint(StrEnum):
    """Data points of the gateway itself.

    The protocol also exposes the Wi-Fi and MQTT passwords. They are left out on
    purpose, as reading them would publish them in clear text.
    """

    FIRMWARE = "sver"
    HARDWARE = "hver"
    MAC = "mac"
    REPORT_CYCLE = "general_cycle"

    # Write only
    RESTART = "reboot"


class Command(IntEnum):
    """Values of the control point."""

    OPEN = 1
    CLOSE = 2
    UNLOCK = 3
    IDENTIFY = 4
    LOCK_OPEN = 5


class Fault(IntEnum):
    """Values of the active fault point."""

    NONE = 0
    OVERVOLTAGE = 1
    UNDERVOLTAGE = 2
    LEAKAGE = 3
    OVERLOAD = 4
    OVERTEMPERATURE = 6
    PHASE_FAILURE = 7
    OVERFREQUENCY = 8
    UNDERFREQUENCY = 9
    BUTTON_TEST = 11
    REMOTE_TEST = 12
    POWER_LIMIT = 13


class EventCause(IntEnum):
    """Values of the cause of the last recorded event."""

    NONE = 0
    OVERLOAD = 1
    OVERVOLTAGE = 2
    UNDERVOLTAGE = 3
    REMOTE_OPENING = 4
    LEAKAGE = 5
    PHASE_FAILURE = 6
    MANUAL_OPENING = 7
    OVERFREQUENCY = 8
    UNDERFREQUENCY = 9
    OVERTEMPERATURE = 11
    VOLTAGE_LOSS = 12  # Only listed in the NB2 Modbus document
    BUTTON_TEST = 13
    REMOTE_TEST = 14
    POWER_LIMIT = 15


class ChangeCause(IntEnum):
    """Values of the cause of the last change of position."""

    NONE = 0
    MANUAL_OPENING = 1
    REMOTE_OPENING = 2
    OVERVOLTAGE = 3
    UNDERVOLTAGE = 4
    PHASE_FAILURE = 5
    OVERLOAD = 6
    SHORT_CIRCUIT = 7
    OVERFREQUENCY = 8
    UNDERFREQUENCY = 9
    OVERTEMPERATURE = 10
    LEAKAGE = 11
    BUTTON_TEST = 12
    REMOTE_TEST = 13
    MANUAL_CLOSING = 100
    REMOTE_CLOSING = 101
    RECLOSING = 102
