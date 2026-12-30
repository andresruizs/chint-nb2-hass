"""Lock platform for the CHINT NB2 integration."""

from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.lock import LockEntity, LockEntityDescription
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
class ChintLockDescription(BreakerEntityDescription, LockEntityDescription):
    """Describe a lock of a breaker."""


LOCKS = (
    ChintLockDescription(
        key="open_lock",
        translation_key="open_lock",
        points=(Point.REMOTE_LOCK,),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ChintConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the locks."""
    async_add_breaker_entities(entry, async_add_entities, LOCKS, BreakerLock)


class BreakerLock(BreakerEntity, LockEntity):
    """Lock that keeps a breaker open."""

    entity_description: ChintLockDescription

    @property
    @override
    def is_locked(self) -> bool | None:
        """Return if the breaker is locked."""
        return self.breaker.locked

    @override
    async def async_lock(self, **kwargs: Any) -> None:
        """Lock the breaker in the open position.

        It has to be open already, so that locking never cuts the power.
        """
        async with self.async_pause_reclosing():
            await self.async_prepare_operation()
            if self.breaker.closed is not False:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="open_before_locking"
                )
            await self.coordinator.async_operate(
                self.breaker, Command.LOCK_OPEN, lambda breaker: breaker.locked is True
            )

    @override
    async def async_unlock(self, **kwargs: Any) -> None:
        """Allow closing the breaker again."""
        await self.async_prepare_operation()
        await self.coordinator.async_operate(
            self.breaker, Command.UNLOCK, lambda breaker: breaker.locked is False
        )
