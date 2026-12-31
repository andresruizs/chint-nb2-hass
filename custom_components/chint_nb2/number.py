"""Number platform for the CHINT NB2 integration."""

from typing import override

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ChintConfigEntry
from .entity import GatewayEntity
from .gateway import GatewayPoint

PARALLEL_UPDATES = 1

REPORT_CYCLE = NumberEntityDescription(
    key="report_cycle",
    translation_key="report_cycle",
    device_class=NumberDeviceClass.DURATION,
    entity_category=EntityCategory.CONFIG,
    entity_registry_enabled_default=False,
    native_min_value=1,
    native_max_value=60,
    native_step=1,
    native_unit_of_measurement=UnitOfTime.MINUTES,
    mode=NumberMode.BOX,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ChintConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the numbers."""
    if GatewayPoint.REPORT_CYCLE in entry.runtime_data.gateway_values:
        async_add_entities([ReportCycleNumber(entry.runtime_data, REPORT_CYCLE)])


class ReportCycleNumber(GatewayEntity, NumberEntity):
    """How often the gateway publishes measurements by itself."""

    @property
    @override
    def native_value(self) -> float | None:
        """Return the period in minutes."""
        value = self.coordinator.gateway_values.get(GatewayPoint.REPORT_CYCLE)
        try:
            return None if value is None else float(value)
        except ValueError:
            return None

    @override
    async def async_set_native_value(self, value: float) -> None:
        """Set the period. The gateway applies it when it restarts."""
        minutes = int(value)
        await self.coordinator.async_execute(
            self.coordinator.client.set_gateway_point(
                GatewayPoint.REPORT_CYCLE, minutes
            )
        )
        self.coordinator.gateway_values[GatewayPoint.REPORT_CYCLE] = minutes
        self.async_write_ha_state()
