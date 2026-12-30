"""Binary sensor platform for the CHINT NB2 integration."""

from dataclasses import dataclass
from typing import override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ChintConfigEntry
from .entity import (
    BreakerEntity,
    BreakerEntityDescription,
    async_add_breaker_entities,
)
from .gateway import Point

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ChintBinarySensorDescription(
    BreakerEntityDescription, BinarySensorEntityDescription
):
    """Describe a binary sensor that is on when its point is not zero."""


BINARY_SENSORS = (
    ChintBinarySensorDescription(
        key="fault",
        translation_key="fault",
        points=(Point.FAULT,),
        device_class=BinarySensorDeviceClass.PROBLEM,
    ),
    ChintBinarySensorDescription(
        key="voltage_lock",
        translation_key="voltage_lock",
        points=(Point.VOLTAGE_LOCK,),
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ChintBinarySensorDescription(
        key="manual_mode",
        translation_key="manual_mode",
        points=(Point.MANUAL_MODE,),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ChintConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    async_add_breaker_entities(
        entry, async_add_entities, BINARY_SENSORS, BreakerBinarySensor
    )


class BreakerBinarySensor(BreakerEntity, BinarySensorEntity):
    """Binary sensor of a breaker."""

    entity_description: ChintBinarySensorDescription

    @property
    @override
    def is_on(self) -> bool | None:
        """Return the state of the sensor."""
        return self.breaker.flag(self.entity_description.points[0])
