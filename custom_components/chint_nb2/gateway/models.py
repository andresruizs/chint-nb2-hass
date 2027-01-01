"""Data models of the gateway client."""

from collections.abc import Mapping
from dataclasses import dataclass, field
import re
from typing import Any, Final, Self

from .const import SCALE_FACTORS, ChangeCause, EventCause, Fault, Point

type PointValue = float | int | str | None

# In model codes 010403XX (and 010407XX) the two hex digits after the prefix
# identify the product and the rated current. Checked on two real NB2LE-40ZT.
_MODEL_CODE: Final = re.compile(r"^01040[37]([0-9a-f])([0-9a-f])$", re.IGNORECASE)
_MODEL_PRODUCTS: Final[dict[str, tuple[str, bool]]] = {
    "0": ("NB2", False),
    "1": ("NB2LE", True),
    "2": ("NB2", False),
    "3": ("NB2LE", True),
    "4": ("NB2", False),
    "5": ("NB2LE", True),
    "7": ("NB2LE", True),
}
_RATED_CURRENTS: Final = (6, 10, 16, 20, 25, 32, 40, 50, 63, 80)
# Only the exact model names verified with real hardware. Other codes still
# tell the product and the rating, but not the series (40ZT, 80ZT...).
_KNOWN_MODEL_NAMES: Final = {
    "01040372": "NB2LE-40ZT C16",
    "01040373": "NB2LE-40ZT C20",
}
_UNKNOWN_MODEL: Final = "NB2"


@dataclass(frozen=True, slots=True)
class ModelInfo:
    """Product information encoded in the model code of a breaker."""

    name: str
    residual: bool | None
    rated_current: int | None


def parse_model(code: str | None) -> ModelInfo:
    """Return the product and rating of a model code, if known."""
    if not code or (match := _MODEL_CODE.fullmatch(code)) is None:
        return ModelInfo(_UNKNOWN_MODEL, None, None)
    if (product := _MODEL_PRODUCTS.get(match[1].lower())) is None:
        return ModelInfo(_UNKNOWN_MODEL, None, None)
    base, residual = product
    index = int(match[2], 16)
    rated = _RATED_CURRENTS[index] if index < len(_RATED_CURRENTS) else None
    name = _KNOWN_MODEL_NAMES.get(code.upper())
    if name is None:
        name = f"{base} C{rated}" if rated is not None else base
    return ModelInfo(name, residual, rated)


# "Pt" is declared as u32 in the point table while the register is signed, so
# exported power would show up as a huge positive value.
_POWER_WRAP: Final[int] = 2**32
_CONVERTED_POWER_WRAP = _POWER_WRAP * SCALE_FACTORS[Point.ACTIVE_POWER]

# Values that can only be converted or raw, as no grid reaches the other reading.
_CONVERTED_FREQUENCY = (40, 70)
_RAW_FREQUENCY = (4000, 7000)
_MIN_RAW_VOLTAGE = 1000

# Voltages below this are noise of an unused input.
_MIN_PHASE_VOLTAGE = 30

# Sent for leakages instead of the documented code. Checked with an NB2LE.
_UNDOCUMENTED_LEAKAGE = 5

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
    if key == Point.FAULT and value == _UNDOCUMENTED_LEAKAGE:
        return Fault.LEAKAGE.value
    if key != Point.ACTIVE_POWER or isinstance(value, str):
        return value
    power: float = value
    if power >= _POWER_WRAP / 2:
        return power - _POWER_WRAP
    if power >= _CONVERTED_POWER_WRAP / 2:
        return round(power - _CONVERTED_POWER_WRAP, 1)
    return power


@dataclass(slots=True)
class PointScale:
    """Find out if a gateway sends raw values or already converted ones.

    The documents of CHINT are not clear about it. It is the same for all the
    breakers of a gateway, so one with voltage is enough to know.
    """

    raw: bool | None = None

    def observe(self, values: Mapping[str, PointValue]) -> None:
        """Look for values that only make sense in one way."""
        raw = converted = False
        for key in SCALE_FACTORS.keys() & values.keys():
            value = values[key]
            if value is None or isinstance(value, str):
                continue
            # Registers are integers, so a fraction has already been converted.
            if value != int(value):
                converted = True
            elif key == Point.FREQUENCY:
                raw |= _RAW_FREQUENCY[0] <= value <= _RAW_FREQUENCY[1]
                converted |= _CONVERTED_FREQUENCY[0] <= value <= _CONVERTED_FREQUENCY[1]
            elif key in (Point.VOLTAGE_A, Point.VOLTAGE_B, Point.VOLTAGE_C):
                raw |= value >= _MIN_RAW_VOLTAGE
        if raw != converted:
            self.raw = raw

    def convert(self, key: str, value: PointValue) -> PointValue:
        """Return a value in its unit, or None if it is not possible to know."""
        factor = SCALE_FACTORS.get(key)
        if factor is None or not value or isinstance(value, str) or self.raw is False:
            return value
        return None if self.raw is None else round(value * factor, 3)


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


@dataclass(frozen=True, slots=True)
class SerialPort:
    """How the gateway talks to a breaker."""

    address: int
    settings: Mapping[str, int]

    @classmethod
    def from_payload(cls, data: Any) -> Self | None:
        """Create it from the Modbus settings of the device list, if valid."""
        if not isinstance(data, dict):
            return None
        address = data.get("addr")
        if not isinstance(address, int) or not 1 <= address <= 247:
            return None
        defaults = {"baud_rate": 19200, "parity": 2, "data_bits": 3, "stop_bits": 1}
        return cls(
            address,
            {
                key: value if isinstance(value := data.get(key), int) else default
                for key, default in defaults.items()
            },
        )


@dataclass(slots=True)
class Breaker:
    """A circuit breaker connected to the gateway."""

    serial: str
    model: str | None = None
    firmware: str | None = None
    hardware: str | None = None
    port: SerialPort | None = None
    online: bool = False
    values: dict[str, PointValue] = field(default_factory=dict)
    """Values as the gateway sends them. Use `get` to have them in their unit."""
    three_phase: bool = False
    scale: PointScale = field(default_factory=PointScale)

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
            port=SerialPort.from_payload(data.get("modbus")),
        )

    @property
    def model_info(self) -> ModelInfo:
        """Return what the model code says about this breaker."""
        return parse_model(self.model)

    @property
    def model_name(self) -> str:
        """Return the model to show in Home Assistant."""
        return self.model_info.name

    @property
    def residual(self) -> bool | None:
        """Return if the breaker has residual current protection, if known."""
        if (residual := self.model_info.residual) is not None:
            return residual
        for point in (Point.LEAKAGE_CURRENT, Point.LEAKAGE_TRIPS):
            value = self.number(point)
            if value is not None and value > 0:
                return True
        return None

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
            if key == Point.REMOTE_LOCK:
                continue  # Always 0, see `set_lock`
            if value is not None or key in self.values:
                self.values[key] = value
        self.scale.observe(update.values)
        if any(
            (voltage := self.number(point)) is not None
            and voltage >= _MIN_PHASE_VOLTAGE
            for point in (Point.VOLTAGE_B, Point.VOLTAGE_C)
        ):
            self.three_phase = True

    def set_lock(self, locked: bool | None) -> None:
        """Store the state of the lock, read from the breaker itself."""
        self.values[Point.REMOTE_LOCK] = None if locked is None else int(locked)

    def get(self, point: Point) -> PointValue:
        """Return a value in its unit."""
        return self.scale.convert(point, self.values.get(point))

    def number(self, point: Point) -> float | int | None:
        """Return a numeric value."""
        value = self.get(point)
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
    def lock_prevents_closing(self) -> bool:
        """Return if the breaker is locked open, or may be."""
        return self.locked is not False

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
