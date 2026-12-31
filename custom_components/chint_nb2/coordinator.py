"""Coordinator for the CHINT NB2 integration."""

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
import logging
import re
from typing import Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import CONF_SERIAL, DEFAULT_SCAN_INTERVAL, DOMAIN, GATEWAY_SETUP_URL
from .gateway import (
    BREAKER_POINTS,
    Breaker,
    BreakerOfflineError,
    Command,
    CommandRejectedError,
    DeviceUpdate,
    GatewayError,
    GatewayPoint,
    GatewayTimeoutError,
    Point,
    PointValue,
)
from .reclosing import Recloser
from .schedules import ScheduleManager
from .transport import async_create_client

_LOGGER = logging.getLogger(__name__)

type ChintConfigEntry = ConfigEntry[ChintCoordinator]
type PointContext = tuple[str, tuple[Point, ...]]

# Needed to operate the breaker safely, whatever entities are enabled.
STATUS_POINTS: Final = (
    Point.FAULT,
    Point.SWITCH,
    Point.VOLTAGE_LOCK,
    Point.MANUAL_MODE,
)

ERROR_KEYS: Final[dict[type[GatewayError], str]] = {
    BreakerOfflineError: "breaker_offline",
    CommandRejectedError: "command_rejected",
    GatewayTimeoutError: "gateway_timeout",
}

# The only format that works in real gateways. They come with the time of China.
_TIME_ZONE = re.compile(r"UTC([+-](?:\d|1[0-4]))")
_FACTORY_UTC_OFFSET: Final = 8

# Its address and its time zone may change.
GATEWAY_READ_INTERVAL: Final = timedelta(minutes=10)
# The search takes about a minute, and then the gateway restarts.
SEARCH_DURATION: Final = timedelta(minutes=3)

# Seconds to wait before each check that a command took effect.
CONFIRM_DELAYS: Final = (1, 2, 3, 4)


class ChintCoordinator(DataUpdateCoordinator[dict[str, Breaker]]):
    """Keep the state of the breakers of one gateway.

    The gateway pushes changes of state, but measurements only every few minutes,
    so these are also polled.
    """

    config_entry: ChintConfigEntry
    gateway_device_id: str

    def __init__(self, hass: HomeAssistant, entry: ChintConfigEntry) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=timedelta(
                seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        self.serial: str = entry.data[CONF_SERIAL]
        self.client = async_create_client(hass, self.serial, self._handle_report)
        self.breakers: dict[str, Breaker] = {}
        self.registered: set[str] = set()
        self.reclosers: defaultdict[str, Recloser] = defaultdict(Recloser)
        self.gateway_values: dict[str, PointValue] = {}
        self.schedules = ScheduleManager(hass, self)
        self._gateway_read: datetime | None = None
        self._gateway_answers = True
        self._search_end: datetime | None = None
        self._synced: set[str] = set()

    @property
    def issue_id(self) -> str:
        """Return the id of the issue about a gateway without breakers."""
        return f"no_breakers_{self.config_entry.entry_id}"

    @property
    def is_searching(self) -> bool:
        """Return if the gateway is searching for breakers, and its list is empty."""
        return self._search_end is not None and dt_util.utcnow() < self._search_end

    @property
    def gateway_time_zone(self) -> timezone:
        """Return the time zone of the gateway, which sets the clock of breakers."""
        value = self.gateway_values.get(GatewayPoint.TIME_ZONE)
        match = _TIME_ZONE.fullmatch(value) if isinstance(value, str) else None
        offset = int(match[1]) if match else _FACTORY_UTC_OFFSET
        return timezone(timedelta(hours=offset))

    async def _async_update_data(self) -> dict[str, Breaker]:
        """Read the breakers of the gateway."""
        try:
            listed = await self.client.get_breakers()
            await self._async_read_gateway()
            self._update_registered(listed)
            for breaker in listed:
                await self._async_read_breaker(self.breakers[breaker.serial])
        except GatewayError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"serial": self.serial, "error": str(err)},
            ) from err
        return self.breakers

    @callback
    def _update_registered(self, listed: list[Breaker]) -> None:
        """Update the known breakers with the ones registered in the gateway."""
        self.registered = {breaker.serial for breaker in listed}
        for breaker in listed:
            if known := self.breakers.get(breaker.serial):
                known.model = breaker.model
                known.firmware = breaker.firmware
                known.hardware = breaker.hardware
                known.port = breaker.port
            else:
                self.breakers[breaker.serial] = breaker
        for serial, breaker in self.breakers.items():
            if serial not in self.registered:
                breaker.online = False

        if self.registered:
            ir.async_delete_issue(self.hass, DOMAIN, self.issue_id)
        elif not self.is_searching:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self.issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="no_breakers",
                translation_placeholders={
                    "serial": self.serial,
                    "url": GATEWAY_SETUP_URL,
                },
            )

    async def _async_read_gateway(self) -> None:
        """Read the data of the gateway. Old firmware may not support it."""
        now = dt_util.utcnow()
        if not self._gateway_answers or (
            self._gateway_read and now - self._gateway_read < GATEWAY_READ_INTERVAL
        ):
            return
        self._gateway_read = now
        try:
            update = await self.client.get_points(
                self.serial,
                [
                    point
                    for point in GatewayPoint
                    if point not in (GatewayPoint.RESTART, GatewayPoint.BROKER_HOST)
                ],
            )
        except GatewayTimeoutError:
            _LOGGER.debug("Gateway %s does not report its own data", self.serial)
            self._gateway_answers = bool(self.gateway_values)
            return
        self.gateway_values = {
            key: value for key, value in update.values.items() if value is not None
        }

    async def _async_read_breaker(self, breaker: Breaker) -> None:
        """Read the points of a breaker that are in use."""
        points: set[Point] = set(STATUS_POINTS)
        if breaker.values:
            context: PointContext
            for context in self.async_contexts():
                if context[0] == breaker.serial:
                    points.update(context[1])
            points.discard(Point.REMOTE_LOCK)
        else:
            # Read everything to find out what this model supports.
            points.update(BREAKER_POINTS)
        try:
            breaker.apply(await self.client.get_points(breaker.serial, sorted(points)))
        except GatewayTimeoutError as err:
            _LOGGER.debug("Breaker %s could not be read: %s", breaker.serial, err)
            breaker.online = False
        if breaker.online:
            breaker.set_lock(await self.client.get_lock(breaker))
        if not breaker.online:
            # The clock may have stopped if the breaker lost its supply.
            self._synced.discard(breaker.serial)
        elif breaker.serial not in self._synced:
            self._synced.add(breaker.serial)
            await self._async_sync_time_on_start(breaker)

    async def _async_sync_time_on_start(self, breaker: Breaker) -> None:
        """Set the clock of the breaker, which dates the trips."""
        try:
            await self.client.set_point(breaker.serial, Point.SYNC_TIME, 1)
        except (BreakerOfflineError, CommandRejectedError, GatewayTimeoutError) as err:
            _LOGGER.debug("Clock of %s was not set: %s", breaker.serial, err)

    @callback
    def _handle_report(self, updates: list[DeviceUpdate]) -> None:
        """Process values pushed by the gateway."""
        if self.data is None:
            return  # The first refresh is still reading everything
        changed = False
        refresh = not self.last_update_success
        for update in updates:
            if breaker := self.breakers.get(update.serial):
                breaker.apply(update)
                changed = True
            elif update.serial != self.serial:
                refresh = True
        if changed:
            self.async_update_listeners()
        if refresh:
            self.config_entry.async_create_task(
                self.hass, self.async_request_refresh(), eager_start=False
            )

    async def async_execute(self, request: Awaitable[None]) -> None:
        """Run a request to the gateway made by an action of the user."""
        try:
            await request
        except GatewayError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=ERROR_KEYS.get(type(err), "gateway_error"),
            ) from err

    async def async_search_breakers(self) -> None:
        """Make the gateway search for breakers."""
        await self.async_execute(self.client.search_breakers())
        self._search_end = dt_util.utcnow() + SEARCH_DURATION
        self.schedules.async_forget()

    async def async_operate(
        self,
        breaker: Breaker,
        command: Command,
        is_done: Callable[[Breaker], bool],
        *,
        is_wanted: Callable[[], bool] | None = None,
    ) -> None:
        """Send a command and wait until the breaker confirms the new state."""
        await self.async_execute(
            self.client.send_command(breaker.serial, command, is_wanted=is_wanted)
        )
        for delay in CONFIRM_DELAYS:
            await asyncio.sleep(delay)
            await self.async_read_status(breaker)
            if is_done(breaker):
                return
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="not_confirmed"
        )

    async def async_read_status(
        self, breaker: Breaker, extra: tuple[Point, ...] = ()
    ) -> None:
        """Read the state of a breaker now, before or after operating it."""

        async def read() -> None:
            breaker.apply(
                await self.client.get_points(breaker.serial, (*STATUS_POINTS, *extra))
            )
            if breaker.online:
                breaker.set_lock(await self.client.get_lock(breaker))

        await self.async_execute(read())
        self.async_update_listeners()
