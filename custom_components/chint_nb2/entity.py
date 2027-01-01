"""Base entities for the CHINT NB2 integration."""

from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass

from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity, EntityDescription
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import ChintConfigEntry, ChintCoordinator
from .gateway import Breaker, Point


@dataclass(frozen=True, kw_only=True)
class BreakerEntityDescription(EntityDescription):
    """Describe an entity of a breaker."""

    points: tuple[Point, ...] = ()
    """Points the entity needs. The first one has to be supported by the breaker."""

    three_phase_only: bool = False
    residual_only: bool = False

    def is_supported(self, breaker: Breaker) -> bool:
        """Return if the breaker provides the data of the entity."""
        if self.three_phase_only and not breaker.three_phase:
            return False
        if self.residual_only and breaker.residual is False:
            return False
        return not self.points or self.points[0] in breaker.values


class BreakerEntity(CoordinatorEntity[ChintCoordinator]):
    """Entity of a breaker."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: ChintCoordinator,
        breaker: Breaker,
        description: BreakerEntityDescription,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, context=(breaker.serial, description.points))
        self.breaker = breaker
        self.entity_description = description
        self._attr_unique_id = f"{breaker.serial}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, breaker.serial)},
            manufacturer=MANUFACTURER,
            model=breaker.model_name,
            model_id=breaker.model,
            name=f"NB2 {breaker.serial[-6:]}",
            serial_number=breaker.serial,
            sw_version=breaker.firmware,
            hw_version=breaker.hardware,
            via_device_id=coordinator.gateway_device_id,
        )

    @property
    def available(self) -> bool:
        """Return if the breaker is reachable."""
        return super().available and self.breaker.online

    @asynccontextmanager
    async def async_pause_reclosing(self) -> AsyncGenerator[None]:
        """Keep the automatic reclosing from undoing an operation of the user."""
        recloser = self.coordinator.reclosers[self.breaker.serial]
        recloser.pause()
        try:
            yield
        finally:
            # A reading taken before the breaker moved may have resumed it.
            recloser.pause()

    async def async_prepare_operation(self) -> None:
        """Read the state again, and raise if remote control is disabled."""
        await self.coordinator.async_read_status(self.breaker)
        if self.breaker.manual_mode:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="manual_mode"
            )


class GatewayEntity(CoordinatorEntity[ChintCoordinator]):
    """Entity of the gateway."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: ChintCoordinator, description: EntityDescription
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.serial}_{description.key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, coordinator.serial)})


@callback
def async_add_breaker_entities[DescriptionT: BreakerEntityDescription](
    entry: ChintConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    descriptions: Sequence[DescriptionT],
    create: Callable[[ChintCoordinator, Breaker, DescriptionT], Entity],
) -> None:
    """Add the entities of every breaker, now and when new data appears."""
    coordinator = entry.runtime_data
    added: dict[str, set[str]] = {}

    @callback
    def add_new_entities() -> None:
        for serial in added.keys() - coordinator.breakers.keys():
            del added[serial]
        entities: list[Entity] = []
        for serial, breaker in coordinator.breakers.items():
            keys = added.setdefault(serial, set())
            for description in descriptions:
                if description.key not in keys and description.is_supported(breaker):
                    keys.add(description.key)
                    entities.append(create(coordinator, breaker, description))
        if entities:
            async_add_entities(entities)

    add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(add_new_entities))
