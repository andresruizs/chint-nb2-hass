"""Button platform for the CHINT NB2 integration."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import override

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ChintConfigEntry
from .entity import (
    BreakerEntity,
    BreakerEntityDescription,
    GatewayEntity,
    async_add_breaker_entities,
)
from .gateway import Command, GatewayClient, Point

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class ChintButtonDescription(BreakerEntityDescription, ButtonEntityDescription):
    """Describe a button of a breaker."""

    press_fn: Callable[[GatewayClient, str], Awaitable[None]]


BUTTONS = (
    ChintButtonDescription(
        key="identify",
        device_class=ButtonDeviceClass.IDENTIFY,
        entity_category=EntityCategory.DIAGNOSTIC,
        press_fn=lambda client, serial: client.send_command(serial, Command.IDENTIFY),
    ),
    ChintButtonDescription(
        key="sync_time",
        translation_key="sync_time",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client, serial: client.set_point(serial, Point.SYNC_TIME, 1),
    ),
)

SEARCH = ButtonEntityDescription(
    key="search_breakers",
    translation_key="search_breakers",
    entity_category=EntityCategory.CONFIG,
)

RESTART = ButtonEntityDescription(
    key="restart",
    device_class=ButtonDeviceClass.RESTART,
    entity_category=EntityCategory.CONFIG,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ChintConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            GatewayRestartButton(coordinator, RESTART),
            GatewaySearchButton(coordinator, SEARCH),
        ]
    )
    async_add_breaker_entities(entry, async_add_entities, BUTTONS, BreakerButton)


class BreakerButton(BreakerEntity, ButtonEntity):
    """Button of a breaker."""

    entity_description: ChintButtonDescription

    @override
    async def async_press(self) -> None:
        """Send the request of the button."""
        await self.coordinator.async_execute(
            self.entity_description.press_fn(
                self.coordinator.client, self.breaker.serial
            )
        )


class GatewayRestartButton(GatewayEntity, ButtonEntity):
    """Button that restarts the gateway."""

    @override
    async def async_press(self) -> None:
        """Restart the gateway."""
        await self.coordinator.async_execute(self.coordinator.client.restart())


class GatewaySearchButton(GatewayEntity, ButtonEntity):
    """Button that makes the gateway search for breakers."""

    @override
    async def async_press(self) -> None:
        """Search for the breakers connected to the gateway."""
        await self.coordinator.async_search_breakers()
