"""Switch platform for the CHINT NB2 integration."""

from dataclasses import dataclass
from datetime import datetime
import logging
from typing import Any, override

from homeassistant.components.switch import (
    SwitchDeviceClass,
    SwitchEntity,
    SwitchEntityDescription,
)
from homeassistant.const import STATE_ON, EntityCategory
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import ChintConfigEntry, ChintCoordinator
from .entity import (
    BreakerEntity,
    BreakerEntityDescription,
    async_add_breaker_entities,
)
from .gateway import Breaker, Command, Point
from .reclosing import DELAYS, RECLOSING_POINTS, Step

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class ChintSwitchDescription(BreakerEntityDescription, SwitchEntityDescription):
    """Describe a switch of a breaker."""


SWITCHES = (ChintSwitchDescription(key="breaker", points=(Point.SWITCH,)),)

AUTO_RECLOSE_SWITCHES = (
    ChintSwitchDescription(
        key="auto_reclose",
        translation_key="auto_reclose",
        # Older breakers do not record it, so a short circuit could go unnoticed.
        points=RECLOSING_POINTS,
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ChintConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches."""
    async_add_breaker_entities(entry, async_add_entities, SWITCHES, BreakerSwitch)
    async_add_breaker_entities(
        entry, async_add_entities, AUTO_RECLOSE_SWITCHES, AutoRecloseSwitch
    )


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
        if self.breaker.lock_prevents_closing:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="locked"
            )
        await self.coordinator.async_operate(
            self.breaker, Command.CLOSE, lambda breaker: breaker.closed is True
        )
        # The user has checked the circuit, so earlier attempts no longer count.
        recloser = self.coordinator.reclosers[self.breaker.serial]
        recloser.reset()
        recloser.observe(self.breaker, dt_util.utcnow())

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Open the breaker."""
        async with self.async_pause_reclosing():
            await self.async_prepare_operation()
            await self.coordinator.async_operate(
                self.breaker, Command.OPEN, lambda breaker: breaker.closed is False
            )


class AutoRecloseSwitch(BreakerEntity, SwitchEntity, RestoreEntity):
    """Setting that closes a breaker again after some trips."""

    entity_description: ChintSwitchDescription
    _attr_is_on = False

    def __init__(
        self,
        coordinator: ChintCoordinator,
        breaker: Breaker,
        description: ChintSwitchDescription,
    ) -> None:
        """Initialize the setting."""
        super().__init__(coordinator, breaker, description)
        self._recloser = coordinator.reclosers[breaker.serial]
        self._cancel_timer: CALLBACK_TYPE | None = None
        self._running = False
        self._issue_id = f"reclosing_stopped_{breaker.serial}"

    @property
    @override
    def available(self) -> bool:
        """Return True, as the setting does not depend on the breaker."""
        return True

    @override
    async def async_added_to_hass(self) -> None:
        """Restore the setting."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) and last.state == STATE_ON:
            self._start()

    @override
    async def async_will_remove_from_hass(self) -> None:
        """Stop reclosing."""
        await super().async_will_remove_from_hass()
        self._stop()

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the automatic reclosing."""
        self._start()
        self.async_write_ha_state()

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the automatic reclosing."""
        self._stop()
        self.async_write_ha_state()

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        """Look for trips."""
        if self.is_on:
            self._observe()
        super()._handle_coordinator_update()

    @callback
    def _start(self) -> None:
        """Start looking for trips."""
        self._attr_is_on = True
        self._recloser.reset()
        self._observe()

    @callback
    def _stop(self) -> None:
        """Forget about any trip."""
        self._attr_is_on = False
        self._recloser.reset()
        self._cancel()
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)

    @callback
    def _cancel(self) -> None:
        """Cancel the timer."""
        if self._cancel_timer:
            self._cancel_timer()
            self._cancel_timer = None

    @callback
    def _observe(self) -> None:
        """Process the state of the breaker."""
        if not self.breaker.online:
            return
        now = dt_util.utcnow()
        self._recloser.observe(self.breaker, now)
        if self.breaker.closed:
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
        if (due := self._recloser.due) and not self._running:
            self._set_timer(max(due, now))
        else:
            self._cancel()

    @callback
    def _set_timer(self, when: datetime) -> None:
        """Set when to take the next step."""
        self._cancel()
        self._cancel_timer = async_track_point_in_utc_time(
            self.hass, self._handle_timer, when
        )

    @callback
    def _handle_timer(self, now: datetime) -> None:
        """Take the next step without blocking."""
        self._cancel_timer = None
        self._running = True
        self.coordinator.config_entry.async_create_background_task(
            self.hass, self._async_take_step(now), f"{self.entity_id} reclosing"
        )

    async def _async_take_step(self, now: datetime) -> None:
        """Close the breaker again, if its present state still allows it.

        If the breaker cannot be read, its next update sets a new timer.
        """
        try:
            await self.coordinator.async_read_status(self.breaker, RECLOSING_POINTS)
            if not self.is_on or not self.breaker.online:
                return
            step = self._recloser.next_step(self.breaker, now)
            if step is Step.GIVE_UP:
                self._create_issue()
            elif step is Step.RECLOSE:
                _LOGGER.info(
                    "Reclosing %s after a trip (%s), attempt %s of %s",
                    self.entity_id,
                    self.breaker.trip_cause,
                    self._recloser.attempts,
                    len(DELAYS),
                )
                await self.coordinator.async_operate(
                    self.breaker,
                    Command.CLOSE,
                    lambda breaker: breaker.closed is True,
                    is_wanted=lambda: bool(self.is_on) and not self._recloser.hold,
                )
        except HomeAssistantError as err:
            _LOGGER.warning("%s could not reclose the breaker: %s", self.entity_id, err)
        finally:
            self._running = False
            if self.is_on and (due := self._recloser.due) and due > dt_util.utcnow():
                self._set_timer(due)

    @callback
    def _create_issue(self) -> None:
        """Tell the user that the breaker stays open."""
        device = self.device_entry
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self._issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="reclosing_stopped",
            translation_placeholders={
                "name": (device and (device.name_by_user or device.name))
                or self.breaker.serial,
                "attempts": str(len(DELAYS)),
            },
        )
