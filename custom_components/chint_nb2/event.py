"""Event platform for the CHINT NB2 integration."""

import asyncio
from dataclasses import dataclass
from typing import Final, override

from homeassistant.components.event import EventEntity, EventEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ChintConfigEntry, ChintCoordinator
from .entity import (
    BreakerEntity,
    BreakerEntityDescription,
    async_add_breaker_entities,
)
from .gateway import EVENT_VALUES, TRIP_CAUSES, Breaker, GatewayError, Point, PointValue

PARALLEL_UPDATES = 0

# Seconds that a trip may be delayed to tell what the breaker measured.
VALUES_TIMEOUT: Final = 5

VALUES: Final = {
    "voltage": Point.EVENT_VOLTAGE_A,
    "current": Point.EVENT_CURRENT_A,
    "leakage_current": Point.EVENT_LEAKAGE_CURRENT,
    "frequency": Point.EVENT_FREQUENCY,
    "temperature": Point.EVENT_TEMPERATURE,
}
THREE_PHASE_VALUES: Final = {
    "voltage_l1": Point.EVENT_VOLTAGE_A,
    "voltage_l2": Point.EVENT_VOLTAGE_B,
    "voltage_l3": Point.EVENT_VOLTAGE_C,
    "current_l1": Point.EVENT_CURRENT_A,
    "current_l2": Point.EVENT_CURRENT_B,
    "current_l3": Point.EVENT_CURRENT_C,
    "leakage_current": Point.EVENT_LEAKAGE_CURRENT,
    "frequency": Point.EVENT_FREQUENCY,
    "temperature": Point.EVENT_TEMPERATURE,
}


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
                self.coordinator.config_entry.async_create_task(
                    self.hass, self._async_fire(cause), "chint_nb2 trip"
                )
        super()._handle_coordinator_update()

    async def _async_fire(self, cause: str) -> None:
        """Fire the event with what the breaker measured when it tripped."""
        self._trigger_event(cause, await self._async_read_values())
        self.async_write_ha_state()

    async def _async_read_values(self) -> dict[str, PointValue]:
        """Return the measurements of the trip, or nothing if they cannot be read."""
        breaker = self.breaker
        try:
            async with asyncio.timeout(VALUES_TIMEOUT):
                update = await self.coordinator.client.get_points(
                    breaker.serial, EVENT_VALUES
                )
        except GatewayError, TimeoutError:
            return {}
        return {
            name: value
            for name, point in (
                THREE_PHASE_VALUES if breaker.three_phase else VALUES
            ).items()
            if (value := breaker.scale.convert(point, update.values.get(point)))
            is not None
        }
