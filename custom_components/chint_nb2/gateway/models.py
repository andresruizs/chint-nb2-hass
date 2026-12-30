"""Data models of the gateway client."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Self

from .const import ChangeCause, EventCause, Point

type PointValue = float | int | str | None

# "Pt" is declared as u32 in the point table while the register is signed, so
# exported power would show up as a huge positive value.
_POWER_SCALE = 0.1
_POWER_WRAP = 2**32 * _POWER_SCALE

# Voltages below this are noise of an unused input.
_MIN_PHASE_VOLTAGE = 30

UNKNOWN_CAUSE: Final = "unknown"

_NOT_A_TRIP = frozenset(
    {
        "NONE",
        "MANUAL_OPENING",
        "REMOTE_OPENING",
        "MANUAL_CLOSING",
        "REMOTE_CLOSING",
        "RECLOSING",
    }
)


def _parse_value(key: str, value: Any) -> PointValue:
    """Return a usable value, or None if the gateway could not read it."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    if (
        key == Point.ACTIVE_POWER
        and isinstance(value, int | float)
        and value >= _POWER_WRAP / 2
    ):
        return round(value - _POWER_WRAP, 1)
    return value


@dataclass(frozen=True, slots=True)
class DeviceUpdate:
    """Values received for one device."""

    serial: str
    online: bool | None
    values: Mapping[str, PointValue]

    @classmethod
    def from_payload(cls, data: Any) -> Self | None:
        """Create an update from an item of a device list, if it is valid."""
        if not isinstance(data, dict) or not isinstance(serial := data.get("did"), str):
            return None
        points = data.get("points")
        online = data.get("online")
        return cls(
            serial=serial,
            online=None if online is None else bool(online),
            values={
                item["k"]: _parse_value(item["k"], item.get("v"))
                for item in (points if isinstance(points, list) else [])
                if isinstance(item, dict) and isinstance(item.get("k"), str)
            },
        )


@dataclass(slots=True)
class Breaker:
    """A circuit breaker connected to the gateway."""

    serial: str
    model: str | None = None
    firmware: str | None = None
    hardware: str | None = None
    online: bool = False
    values: dict[str, PointValue] = field(default_factory=dict)
    three_phase: bool = False

    @classmethod
    def from_payload(cls, data: Any) -> Self | None:
        """Create a breaker from an item of the device list, if it is valid."""
        if not isinstance(data, dict) or not isinstance(serial := data.get("did"), str):
            return None
        return cls(
            serial=serial,
            model=data.get("model"),
            firmware=data.get("sver"),
            hardware=data.get("hver"),
        )

    def apply(self, update: DeviceUpdate) -> None:
        """Merge the values of an update.

        A point that has never had a value is not supported by this breaker and
        is left out. One that had it and is now missing becomes unknown.
        """
        if update.online is not None:
            self.online = update.online
        elif any(value is not None for value in update.values.values()):
            self.online = True
        for key, value in update.values.items():
            if value is not None or key in self.values:
                self.values[key] = value
        if any(
            (voltage := self.number(point)) is not None
            and voltage >= _MIN_PHASE_VOLTAGE
            for point in (Point.VOLTAGE_B, Point.VOLTAGE_C)
        ):
            self.three_phase = True

    def number(self, point: Point) -> float | int | None:
        """Return a numeric value."""
        value = self.values.get(point)
        return None if isinstance(value, str) else value

    def flag(self, point: Point) -> bool | None:
        """Return a value that is either zero or not."""
        value = self.number(point)
        return None if value is None else value != 0

    @property
    def closed(self) -> bool | None:
        """Return if the contacts are closed."""
        return self.flag(Point.SWITCH)

    @property
    def locked(self) -> bool | None:
        """Return if remote closing is locked."""
        return self.flag(Point.REMOTE_LOCK)

    @property
    def manual_mode(self) -> bool | None:
        """Return if the selector is in manual, which disables remote control."""
        return self.flag(Point.MANUAL_MODE)

    @property
    def _change_record(self) -> tuple[Point, Point, type[ChangeCause | EventCause]]:
        """Return the points that record why the breaker opened.

        The record of position changes is preferred, as it is the only one that
        includes short circuits. Older breakers only have the record of events.
        """
        if Point.CHANGE_CAUSE in self.values:
            return Point.CHANGE_CAUSE, Point.CHANGE_TIME, ChangeCause
        return Point.EVENT_CAUSE, Point.EVENT_TIME, EventCause

    @property
    def last_change(self) -> tuple[PointValue, PointValue] | None:
        """Return a value that differs every time the breaker records a change."""
        cause, time, _ = self._change_record
        if (value := self.values.get(cause)) is None:
            return None
        return value, self.values.get(time)

    @property
    def trip_cause(self) -> str | None:
        """Return why the breaker tripped, or None if it was not a trip."""
        point, _, causes = self._change_record
        if (value := self.number(point)) is None:
            return None
        try:
            name = causes(int(value)).name
        except ValueError:
            return UNKNOWN_CAUSE
        return None if name in _NOT_A_TRIP else name.lower()


TRIP_CAUSES: Final = tuple(
    sorted(
        {cause.name.lower() for cause in (*ChangeCause, *EventCause)}
        - {name.lower() for name in _NOT_A_TRIP}
        | {UNKNOWN_CAUSE}
    )
)
