"""Keep the schedules of the user in the gateway, which runs them by itself."""

from __future__ import annotations

from datetime import time, timedelta
import logging
from typing import TYPE_CHECKING, Final, TypedDict

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ACTION,
    CONF_BREAKER,
    CONF_ENABLED,
    CONF_SERIAL,
    CONF_TIME,
    CONF_WEEKDAYS,
    DOMAIN,
    SUBENTRY_SCHEDULE,
)
from .gateway import (
    Breaker,
    Command,
    GatewayError,
    Point,
    Rule,
    Schedule,
    plan_rules,
    runs_near,
)
from .transport import async_create_client, async_subscribe

if TYPE_CHECKING:
    from .coordinator import ChintCoordinator

_LOGGER = logging.getLogger(__name__)

# The first one is chosen by default.
ACTIONS: Final = {"turn_off": Command.OPEN, "turn_on": Command.CLOSE}
WEEKDAYS: Final = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

# The gateway has no schedules for a moment while they are replaced.
_QUIET_TIME: Final = timedelta(minutes=2)
_STORAGE_VERSION: Final = 1


class StoredData(TypedDict):
    """What is remembered between restarts."""

    breakers: list[str]
    """Breakers whose schedules in the gateway come from Home Assistant."""


def _async_get_store(hass: HomeAssistant, entry_id: str) -> Store[StoredData]:
    """Return the storage of a gateway."""
    return Store(hass, _STORAGE_VERSION, f"{DOMAIN}.{entry_id}.schedules")


def _must_stay_open(breaker: Breaker) -> bool:
    """Return if somebody has to check the circuit before it is closed."""
    if breaker.locked:
        return True
    return breaker.closed is False and bool(
        breaker.trip_cause or breaker.number(Point.FAULT)
    )


class ScheduleManager:
    """Write the schedules of the user in the gateway when they change.

    The schedules of breakers that have none in Home Assistant are not touched, as
    they come from somewhere else.
    """

    def __init__(self, hass: HomeAssistant, coordinator: ChintCoordinator) -> None:
        """Initialize the manager."""
        self._hass = hass
        self._coordinator = coordinator
        self._entry = coordinator.config_entry
        self._store = _async_get_store(hass, self._entry.entry_id)
        self._managed: set[str] = set()
        self._saved: dict[str, tuple[tuple[Schedule, ...], tuple[Rule, ...]]] = {}
        self._issues: set[str] = set()
        self._running = False

    async def async_start(self) -> None:
        """Start to keep the schedules up to date."""
        if data := await self._store.async_load():
            self._managed.update(data["breakers"])
        entry = self._entry
        entry.async_on_unload(self._coordinator.async_add_listener(self._async_check))
        entry.async_on_unload(
            async_dispatcher_connect(
                self._hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._async_entry_changed
            )
        )
        entry.async_on_unload(self._async_delete_issues)
        self._async_check()

    def saved(self, serial: str) -> list[str]:
        """Return the rules that the gateway has for a breaker."""
        _, rules = self._saved.get(serial, ((), ()))
        return [f"{rule.cron} {rule.command.name}" for rule in rules]

    @callback
    def async_forget(self) -> None:
        """Write everything again, as the gateway may have lost it."""
        self._saved.clear()

    @callback
    def _async_entry_changed(
        self, change: ConfigEntryChange, entry: ConfigEntry
    ) -> None:
        """Apply the changes of the user."""
        if change is ConfigEntryChange.UPDATED and entry is self._entry:
            self._async_check()

    @callback
    def _async_check(self) -> None:
        """Write the schedules if they are not the ones of the gateway."""
        if (
            self._running
            or not self._coordinator.last_update_success
            or self._coordinator.is_searching
            or self._async_next_outdated(set()) is None
        ):
            return
        self._running = True
        self._entry.async_create_background_task(
            self._hass, self._async_sync(), "chint_nb2 schedules"
        )

    async def _async_sync(self) -> None:
        """Write the schedules that changed. The ones that fail wait for a poll."""
        failed: set[str] = set()
        try:
            while serial := self._async_next_outdated(failed):
                if not await self._async_write(serial):
                    failed.add(serial)
        finally:
            self._running = False

    @callback
    def _async_schedules(self, serial: str) -> tuple[Schedule, ...]:
        """Return the schedules that a breaker has to follow now."""
        must_stay_open = _must_stay_open(self._coordinator.breakers[serial])
        return tuple(
            Schedule(
                command,
                time.fromisoformat(data[CONF_TIME]),
                frozenset(WEEKDAYS.index(day) for day in data[CONF_WEEKDAYS]),
            )
            for subentry in self._entry.get_subentries_of_type(SUBENTRY_SCHEDULE)
            if (data := subentry.data)[CONF_BREAKER] == serial
            and data[CONF_ENABLED]
            and not (
                (command := ACTIONS[data[CONF_ACTION]]) is Command.CLOSE
                and must_stay_open
            )
        )

    @callback
    def _async_plan(self, serial: str) -> tuple[tuple[Schedule, ...], tuple[Rule, ...]]:
        """Return the schedules of a breaker and their rules."""
        schedules = self._async_schedules(serial)
        return schedules, plan_rules(
            schedules,
            dt_util.get_default_time_zone(),
            self._coordinator.gateway_time_zone,
            dt_util.utcnow(),
        )

    @callback
    def _async_next_outdated(self, ignored: set[str]) -> str | None:
        """Return a breaker whose schedules have to be written."""
        for serial in sorted(self._coordinator.registered - ignored):
            schedules, rules = self._async_plan(serial)
            if not rules and serial not in self._managed:
                continue
            saved_schedules, saved_rules = self._saved.get(serial, (None, None))
            if rules == saved_rules:
                continue
            if schedules == saved_schedules and runs_near(
                schedules,
                dt_util.get_default_time_zone(),
                dt_util.utcnow(),
                _QUIET_TIME,
            ):
                continue  # Only a renewal, which can wait
            return serial
        return None

    async def _async_write(self, serial: str) -> bool:
        """Write the schedules of a breaker and return if the gateway has them."""
        schedules, rules = self._async_plan(serial)
        self._saved.pop(serial, None)
        if serial not in self._managed:
            # Before writing them, so they are never left behind.
            self._managed.add(serial)
            await self._async_save()
        try:
            await self._coordinator.client.set_rules(serial, rules)
        except GatewayError as err:
            _LOGGER.debug("Schedules of %s were not saved: %s", serial, err)
            self._async_create_issue(serial)
            return False
        self._saved[serial] = (schedules, rules)
        if not rules:
            self._managed.discard(serial)
            await self._async_save()
        if serial in self._issues:
            self._issues.discard(serial)
            ir.async_delete_issue(self._hass, DOMAIN, _issue_id(serial))
        return True

    async def _async_save(self) -> None:
        """Remember which breakers have schedules in the gateway."""
        await self._store.async_save({"breakers": sorted(self._managed)})

    @callback
    def _async_create_issue(self, serial: str) -> None:
        """Tell the user that the gateway does not have the schedules."""
        self._issues.add(serial)
        ir.async_create_issue(
            self._hass,
            DOMAIN,
            _issue_id(serial),
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="schedules_not_saved",
            translation_placeholders={
                "name": async_breaker_name(self._hass, self._entry, serial)
            },
        )

    @callback
    def _async_delete_issues(self) -> None:
        """Delete the issues when the entry is unloaded."""
        while self._issues:
            ir.async_delete_issue(self._hass, DOMAIN, _issue_id(self._issues.pop()))


def _issue_id(serial: str) -> str:
    """Return the id of the issue about the schedules of a breaker."""
    return f"schedules_not_saved_{serial}"


@callback
def async_breaker_name(hass: HomeAssistant, entry: ConfigEntry, serial: str) -> str:
    """Return the name that the user gave to a breaker."""
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, serial), entry.entry_id
    )
    return (device and (device.name_by_user or device.name)) or f"NB2 {serial[-6:]}"


async def async_remove_schedules(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete the schedules from the gateway, or it would run them forever."""
    store = _async_get_store(hass, entry.entry_id)
    data = await store.async_load()
    if data and data["breakers"]:
        client = async_create_client(hass, entry.data[CONF_SERIAL])
        try:
            unsubscribe = await async_subscribe(hass, client)
            try:
                for serial in data["breakers"]:
                    await client.set_rules(serial, ())
            finally:
                unsubscribe()
        except GatewayError as err:
            _LOGGER.warning(
                "The gateway %s may keep running its schedules, as they could not be "
                "deleted: %s",
                entry.title,
                err,
            )
    await store.async_remove()
