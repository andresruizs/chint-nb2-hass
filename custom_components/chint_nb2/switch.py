"""Switch platform for the CHINT NB2 integration."""

from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.switch import (
    SwitchDeviceClass,
    SwitchEntity,
    SwitchEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import ChintConfigEntry
from .entity import (
    BreakerEntity,
    BreakerEntityDescription,
    async_add_breaker_entities,
)
from .gateway import Command, Point

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class ChintSwitchDescription(BreakerEntityDescription, SwitchEntityDescription):
    """Describe a switch of a breaker."""


SWITCHES = (ChintSwitchDescription(key="breaker", points=(Point.SWITCH,)),)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ChintConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches."""
    async_add_breaker_entities(entry, async_add_entities, SWITCHES, BreakerSwitch)


class BreakerSwitch(BreakerEntity, SwitchEntity):
    """Contacts of a breaker."""

    entity_description: ChintSwitchDescription
    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_name = None

    @property
    @override
    def is_on(self) -> bool | None:
        """Return if the breaker is closed."""
        return self.breaker.closed

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Close the breaker.

        A locked breaker is never unlocked from here: somebody may be working on
        the circuit.
        """
        await self.async_prepare_operation()
        if (
            Point.REMOTE_LOCK in self.breaker.values
            and self.breaker.locked is not False
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="locked"
            )
        await self.coordinator.async_operate(
            self.breaker, Command.CLOSE, lambda breaker: breaker.closed is True
        )

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Open the breaker."""
        await self.async_prepare_operation()
        await self.coordinator.async_operate(
            self.breaker, Command.OPEN, lambda breaker: breaker.closed is False
        )
