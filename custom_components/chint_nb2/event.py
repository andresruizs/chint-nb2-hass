"""Event platform for the CHINT NB2 integration."""

from dataclasses import dataclass
from typing import override

from homeassistant.components.event import EventEntity, EventEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ChintConfigEntry, ChintCoordinator
from .entity import (
    BreakerEntity,
    BreakerEntityDescription,
    async_add_breaker_entities,
)
from .gateway import TRIP_CAUSES, Breaker, Point

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ChintEventDescription(BreakerEntityDescription, EventEntityDescription):
    """Describe an event of a breaker."""


EVENTS = (
    ChintEventDescription(
        key="trip",
        translation_key="trip",
        event_types=list(TRIP_CAUSES),
        points=(
            Point.EVENT_CAUSE,
            Point.EVENT_TIME,
            Point.CHANGE_CAUSE,
            Point.CHANGE_TIME,
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ChintConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the events."""
    async_add_breaker_entities(entry, async_add_entities, EVENTS, BreakerTripEvent)


class BreakerTripEvent(BreakerEntity, EventEntity):
    """Event fired when a breaker trips."""

    entity_description: ChintEventDescription

    def __init__(
        self,
        coordinator: ChintCoordinator,
        breaker: Breaker,
        description: ChintEventDescription,
    ) -> None:
        """Initialize the event."""
        super().__init__(coordinator, breaker, description)
        self._last_change = breaker.last_change

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        """Fire the event if the breaker recorded a new trip."""
        change = self.breaker.last_change
        if change is not None and change != self._last_change:
            is_new = self._last_change is not None
            self._last_change = change
            if is_new and (cause := self.breaker.trip_cause):
                self._trigger_event(cause)
        super()._handle_coordinator_update()
