"""Sensor platform for the CHINT NB2 integration."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, tzinfo
from enum import IntEnum
from typing import Final, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfApparentPower,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfReactiveEnergy,
    UnitOfReactivePower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import ChintConfigEntry, ChintCoordinator
from .entity import (
    BreakerEntity,
    BreakerEntityDescription,
    GatewayEntity,
    async_add_breaker_entities,
)
from .gateway import (
    Breaker,
    ChangeCause,
    EventCause,
    Fault,
    GatewayPoint,
    Point,
    PointValue,
)

PARALLEL_UPDATES = 0

# A breaker whose clock has never been set starts counting in the year 2000.
_FIRST_VALID_YEAR: Final = 2020


def _enum_value(enum: type[IntEnum]) -> Callable[[PointValue], str | None]:
    """Return a function that converts a code into the name of its state."""

    def convert(value: PointValue) -> str | None:
        try:
            return None if value is None else enum(int(value)).name.lower()
        except ValueError:
            return None  # Not documented

    return convert


def _enum_options(enum: type[IntEnum]) -> list[str]:
    """Return the possible states of a code."""
    return [item.name.lower() for item in enum]


def _timestamp(value: PointValue, time_zone: tzinfo) -> datetime | None:
    """Convert a time of the breaker, which does not say its time zone."""
    if not isinstance(value, str) or (parsed := dt_util.parse_datetime(value)) is None:
        return None
    if parsed.year < _FIRST_VALID_YEAR:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=time_zone)
    return parsed


@dataclass(frozen=True, kw_only=True)
class ChintSensorDescription(BreakerEntityDescription, SensorEntityDescription):
    """Describe a sensor of a breaker."""

    value_fn: Callable[[PointValue], float | str | None] = lambda value: value
    three_phase_translation_key: str | None = None
    """Name to use when the breaker has more phases."""


def _voltage(phase: int, point: Point) -> ChintSensorDescription:
    return ChintSensorDescription(
        key=f"voltage_l{phase}",
        translation_key=None if phase == 1 else f"voltage_l{phase}",
        three_phase_translation_key=f"voltage_l{phase}",
        three_phase_only=phase > 1,
        points=(point,),
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
    )


def _current(phase: int, point: Point) -> ChintSensorDescription:
    return ChintSensorDescription(
        key=f"current_l{phase}",
        translation_key=None if phase == 1 else f"current_l{phase}",
        three_phase_translation_key=f"current_l{phase}",
        three_phase_only=phase > 1,
        points=(point,),
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=2,
    )


def _phase_power(phase: int, point: Point) -> ChintSensorDescription:
    return ChintSensorDescription(
        key=f"power_l{phase}",
        translation_key=f"power_l{phase}",
        three_phase_only=True,
        points=(point,),
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    )


def _phase_power_factor(phase: int, point: Point) -> ChintSensorDescription:
    return ChintSensorDescription(
        key=f"power_factor_l{phase}",
        translation_key=f"power_factor_l{phase}",
        three_phase_only=True,
        points=(point,),
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        entity_registry_enabled_default=False,
    )


SENSORS = (
    _voltage(1, Point.VOLTAGE_A),
    _voltage(2, Point.VOLTAGE_B),
    _voltage(3, Point.VOLTAGE_C),
    _current(1, Point.CURRENT_A),
    _current(2, Point.CURRENT_B),
    _current(3, Point.CURRENT_C),
    ChintSensorDescription(
        key="power",
        points=(Point.ACTIVE_POWER,),
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=1,
    ),
    _phase_power(1, Point.ACTIVE_POWER_A),
    _phase_power(2, Point.ACTIVE_POWER_B),
    _phase_power(3, Point.ACTIVE_POWER_C),
    ChintSensorDescription(
        key="energy",
        points=(Point.ACTIVE_ENERGY,),
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        suggested_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
    ),
    ChintSensorDescription(
        key="frequency",
        points=(Point.FREQUENCY,),
        device_class=SensorDeviceClass.FREQUENCY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        suggested_display_precision=2,
    ),
    ChintSensorDescription(
        key="power_factor",
        points=(Point.POWER_FACTOR,),
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    _phase_power_factor(1, Point.POWER_FACTOR_A),
    _phase_power_factor(2, Point.POWER_FACTOR_B),
    _phase_power_factor(3, Point.POWER_FACTOR_C),
    # Known NB2 models without residual current protection do not report these
    # points. Recognised NB2LE models enable them by default; unknown models
    # keep them disabled until the user checks the breaker.
    ChintSensorDescription(
        key="leakage_current",
        translation_key="leakage_current",
        points=(Point.LEAKAGE_CURRENT,),
        residual_only=True,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.MILLIAMPERE,
        entity_registry_enabled_default=False,
    ),
    ChintSensorDescription(
        key="reactive_power",
        points=(Point.REACTIVE_POWER,),
        device_class=SensorDeviceClass.REACTIVE_POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfReactivePower.VOLT_AMPERE_REACTIVE,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
    ChintSensorDescription(
        key="reactive_energy",
        points=(Point.REACTIVE_ENERGY,),
        device_class=SensorDeviceClass.REACTIVE_ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfReactiveEnergy.VOLT_AMPERE_REACTIVE_HOUR,
        suggested_unit_of_measurement=UnitOfReactiveEnergy.KILO_VOLT_AMPERE_REACTIVE_HOUR,
        suggested_display_precision=2,
        entity_registry_enabled_default=False,
    ),
    ChintSensorDescription(
        key="apparent_power",
        points=(Point.APPARENT_POWER,),
        device_class=SensorDeviceClass.APPARENT_POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfApparentPower.VOLT_AMPERE,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
    ChintSensorDescription(
        key="temperature",
        points=(Point.CHIP_TEMPERATURE,),
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ChintSensorDescription(
        key="active_fault",
        translation_key="active_fault",
        points=(Point.FAULT,),
        device_class=SensorDeviceClass.ENUM,
        options=_enum_options(Fault),
        value_fn=_enum_value(Fault),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ChintSensorDescription(
        key="last_event",
        translation_key="last_event",
        points=(Point.EVENT_CAUSE,),
        device_class=SensorDeviceClass.ENUM,
        options=_enum_options(EventCause),
        value_fn=_enum_value(EventCause),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ChintSensorDescription(
        key="last_event_time",
        translation_key="last_event_time",
        points=(Point.EVENT_TIME,),
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ChintSensorDescription(
        key="last_change",
        translation_key="last_change",
        points=(Point.CHANGE_CAUSE,),
        device_class=SensorDeviceClass.ENUM,
        options=_enum_options(ChangeCause),
        value_fn=_enum_value(ChangeCause),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ChintSensorDescription(
        key="last_change_time",
        translation_key="last_change_time",
        points=(Point.CHANGE_TIME,),
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ChintSensorDescription(
        key="operations",
        translation_key="operations",
        points=(Point.OPERATIONS,),
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ChintSensorDescription(
        key="leakage_trips",
        translation_key="leakage_trips",
        points=(Point.LEAKAGE_TRIPS,),
        residual_only=True,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
)


IP_ADDRESS = SensorEntityDescription(
    key="ip_address",
    translation_key="ip_address",
    entity_category=EntityCategory.DIAGNOSTIC,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ChintConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    if GatewayPoint.IP_ADDRESS in entry.runtime_data.gateway_values:
        async_add_entities([GatewayAddressSensor(entry.runtime_data, IP_ADDRESS)])
    async_add_breaker_entities(entry, async_add_entities, SENSORS, BreakerSensor)


class GatewayAddressSensor(GatewayEntity, SensorEntity):
    """Address of the gateway in the network."""

    @property
    @override
    def native_value(self) -> str | None:
        """Return the address."""
        value = self.coordinator.gateway_values.get(GatewayPoint.IP_ADDRESS)
        return value if isinstance(value, str) else None


class BreakerSensor(BreakerEntity, SensorEntity):
    """Sensor of a breaker."""

    entity_description: ChintSensorDescription

    def __init__(
        self,
        coordinator: ChintCoordinator,
        breaker: Breaker,
        description: ChintSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, breaker, description)
        if breaker.three_phase and description.three_phase_translation_key:
            self._attr_translation_key = description.three_phase_translation_key
        if description.residual_only and breaker.residual is True:
            self._attr_entity_registry_enabled_default = True

    @property
    @override
    def native_value(self) -> float | str | datetime | None:
        """Return the value of the sensor."""
        description = self.entity_description
        if description.device_class is SensorDeviceClass.TIMESTAMP:
            return _timestamp(
                self.breaker.get(description.points[0]),
                self.coordinator.gateway_time_zone,
            )
        return description.value_fn(self.breaker.get(description.points[0]))
