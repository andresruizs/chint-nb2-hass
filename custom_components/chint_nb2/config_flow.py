"""Config flow for the CHINT NB2 integration."""

import asyncio
from ipaddress import ip_address
import re
from typing import Any, override

from homeassistant.components import mqtt, network
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlowWithReload,
    SubentryFlowResult,
)
from homeassistant.const import CONF_PORT, CONF_SCAN_INTERVAL, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TimeSelector,
)
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo
import probatio as vol
from yarl import URL

from .const import (
    CONF_ACTION,
    CONF_BREAKER,
    CONF_ENABLED,
    CONF_SERIAL,
    CONF_TIME,
    CONF_WEEKDAYS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    GATEWAY_SETUP_URL,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    SUBENTRY_SCHEDULE,
)
from .coordinator import ChintConfigEntry
from .gateway import MAX_RULES_PER_BREAKER, GatewayError, serial_from_topic
from .schedules import ACTIONS, WEEKDAYS, async_breaker_name
from .transport import async_find_gateway, async_probe

SERIAL_PATTERN = re.compile(r"[0-9A-Z]{20}")
SERIAL_SCHEMA = vol.Schema({vol.Required(CONF_SERIAL): str})

DEFAULT_MQTT_PORT = 1883
MQTT_SETUP_PATH = "/config/integrations/dashboard/add?domain=mqtt"


def _title(serial: str) -> str:
    """Return the name of a gateway."""
    return f"SMG {serial[-6:]}"


def _is_reachable(host: str) -> bool:
    """Return whether other devices of the network can use an address."""
    try:
        return not ip_address(host).is_loopback
    except ValueError:
        return "." in host and host != "homeassistant.local"


def _is_ip(host: str) -> bool:
    """Return whether a host is an IP address."""
    try:
        ip_address(host)
    except ValueError:
        return False
    return True


async def _async_broker_address(hass: HomeAssistant) -> dict[str, str]:
    """Return the address of the broker as the gateway has to reach it.

    Home Assistant often uses a name that only exists inside its own machine,
    such as core-mosquitto. The gateway needs the IP address of that machine.
    """
    (entry, *_) = hass.config_entries.async_entries(mqtt.DOMAIN)
    host: str = entry.data[mqtt.CONF_BROKER]
    if not _is_reachable(host):
        internal = URL(hass.config.internal_url or "").host or ""
        host = (
            internal
            if _is_ip(internal) and _is_reachable(internal)
            else await network.async_get_source_ip(hass)
        )
    # The gateway only documents plain MQTT, without TLS or WebSocket.
    plain = (
        mqtt.CONF_CERTIFICATE not in entry.data
        and entry.data.get(mqtt.CONF_TRANSPORT, "tcp") == "tcp"
    )
    port = entry.data.get(CONF_PORT, DEFAULT_MQTT_PORT) if plain else DEFAULT_MQTT_PORT
    return {"host": host, "port": str(port)}


class ChintConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a gateway."""

    VERSION = 1

    _serial: str
    _search: asyncio.Task[str | None] | None = None

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ChintConfigEntry) -> ChintOptionsFlow:
        """Return the options flow."""
        return ChintOptionsFlow()

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(
        cls, config_entry: ChintConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return what can be added to a gateway."""
        return {SUBENTRY_SCHEDULE: ScheduleFlow}

    async def _async_check(self, serial: str) -> dict[str, str]:
        """Check that a gateway answers and return the errors of the form."""
        try:
            await async_probe(self.hass, serial)
        except GatewayError:
            return {"base": "cannot_connect"}
        return {}

    @override
    async def async_step_mqtt(
        self, discovery_info: MqttServiceInfo
    ) -> ConfigFlowResult:
        """Handle a gateway that published a report."""
        serial = serial_from_topic(discovery_info.topic)
        if serial is None or not discovery_info.payload:
            return self.async_abort(reason="invalid_discovery_info")
        await self.async_set_unique_id(serial)
        self._abort_if_unique_id_configured()
        self._serial = serial
        self.context["title_placeholders"] = {"name": _title(serial)}
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask to add a discovered gateway."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._async_check(self._serial)
            if not errors:
                return self.async_create_entry(
                    title=_title(self._serial), data={CONF_SERIAL: self._serial}
                )
        self._set_confirm_only()
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={"serial": self._serial},
            errors=errors,
        )

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask how to add the gateway."""
        if not await mqtt.async_wait_for_mqtt_client(self.hass):
            return self._async_abort_without_mqtt()
        return self.async_show_menu(
            step_id="user", menu_options=["guide", "search", "serial"]
        )

    async def async_step_guide(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Explain how to connect the gateway to the broker."""
        if user_input is not None:
            return await self.async_step_search()
        return self.async_show_form(
            step_id="guide",
            description_placeholders={
                "url": GATEWAY_SETUP_URL,
                **await _async_broker_address(self.hass),
            },
            last_step=False,
        )

    async def async_step_search(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Wait until a gateway appears."""
        if self._search is None:
            configured = self._async_current_ids(include_ignore=False)
            discovered = [
                serial
                for flow in self._async_in_progress(include_uninitialized=True)
                if (serial := flow["context"].get("unique_id"))
                and serial not in configured
            ]
            self._search = self.hass.async_create_background_task(
                async_find_gateway(self.hass, discovered, configured),
                "chint_nb2 search",
            )
        if not self._search.done():
            return self.async_show_progress(
                step_id="search",
                progress_action="search",
                progress_task=self._search,
            )
        try:
            serial = self._search.result()
        except HomeAssistantError:
            serial = None
        self._search = None
        if serial is None:
            return self.async_show_progress_done(next_step_id="not_found")
        self._serial = serial
        return self.async_show_progress_done(next_step_id="found")

    async def async_step_found(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add the gateway that was found."""
        # It has probably been discovered in the meantime.
        await self.async_set_unique_id(self._serial, raise_on_progress=False)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=_title(self._serial), data={CONF_SERIAL: self._serial}
        )

    async def async_step_not_found(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Explain what to check when no gateway appears."""
        return self.async_show_menu(
            step_id="not_found", menu_options=["search", "guide", "serial"]
        )

    async def async_step_serial(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle a gateway added by its serial number."""
        return await self._async_step_serial("serial", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the replacement of the gateway."""
        return await self._async_step_serial("reconfigure", user_input)

    @callback
    def _async_abort_without_mqtt(self) -> ConfigFlowResult:
        """Explain that MQTT is needed first."""
        return self.async_abort(
            reason="mqtt_not_configured",
            description_placeholders={"mqtt_url": MQTT_SETUP_PATH},
        )

    async def _async_step_serial(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Ask for a serial number and check it."""
        if not await mqtt.async_wait_for_mqtt_client(self.hass):
            return self._async_abort_without_mqtt()

        errors: dict[str, str] = {}
        if user_input is not None:
            serial = user_input[CONF_SERIAL].strip().upper()
            if not SERIAL_PATTERN.fullmatch(serial):
                errors[CONF_SERIAL] = "invalid_serial"
            else:
                # The gateway may also have been discovered in the meantime.
                await self.async_set_unique_id(serial, raise_on_progress=False)
                replaces = (
                    self._get_reconfigure_entry()
                    if self.source == SOURCE_RECONFIGURE
                    else None
                )
                if replaces is None or replaces.unique_id != serial:
                    self._abort_if_unique_id_configured()
                errors = await self._async_check(serial)
                if not errors:
                    data = {CONF_SERIAL: serial}
                    if replaces is not None:
                        renamed = replaces.title != _title(replaces.data[CONF_SERIAL])
                        return self.async_update_reload_and_abort(
                            replaces,
                            unique_id=serial,
                            title=replaces.title if renamed else _title(serial),
                            data=data,
                        )
                    return self.async_create_entry(title=_title(serial), data=data)

        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(SERIAL_SCHEMA, user_input),
            errors=errors,
        )


class ChintOptionsFlow(OptionsFlowWithReload):
    """Handle the options of a gateway."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the options."""
        if user_input is not None:
            return self.async_create_entry(
                data={CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL])}
            )
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=self.config_entry.options.get(
                        CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
                    ),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=MAX_SCAN_INTERVAL,
                        step=1,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement=UnitOfTime.SECONDS,
                    )
                )
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)


class ScheduleFlow(ConfigSubentryFlow):
    """Handle a schedule that the gateway runs by itself."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a schedule."""
        return self._async_step_schedule("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change a schedule."""
        return self._async_step_schedule("reconfigure", user_input)

    @callback
    def _async_step_schedule(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> SubentryFlowResult:
        """Ask for a schedule and save it."""
        entry: ChintConfigEntry = self._get_entry()
        if entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")
        names = {
            serial: async_breaker_name(self.hass, entry, serial)
            for serial in entry.runtime_data.registered
        }
        if not names:
            return self.async_abort(reason="no_breakers")
        replaces = (
            self._get_reconfigure_subentry()
            if self.source == SOURCE_RECONFIGURE
            else None
        )

        errors: dict[str, str] = {}
        if user_input is not None:
            others = [
                subentry
                for subentry in entry.get_subentries_of_type(SUBENTRY_SCHEDULE)
                if subentry is not replaces
                and subentry.data[CONF_BREAKER] == user_input[CONF_BREAKER]
            ]
            if not user_input[CONF_WEEKDAYS]:
                errors[CONF_WEEKDAYS] = "no_weekdays"
            elif len(others) >= MAX_RULES_PER_BREAKER:
                errors["base"] = "too_many_schedules"
            else:
                # The gateway runs them to the minute.
                at = cv.time(user_input[CONF_TIME])
                data = {**user_input, CONF_TIME: f"{at:%H:%M}"}
                action = "ON" if data[CONF_ACTION] == "turn_on" else "OFF"
                title = f"{names[data[CONF_BREAKER]]}: {action} {data[CONF_TIME]}"
                if replaces is not None:
                    return self.async_update_and_abort(
                        entry, replaces, title=title, data=data
                    )
                return self.async_create_entry(title=title, data=data)

        schema = vol.Schema(
            {
                vol.Required(CONF_BREAKER): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=serial, label=name)
                            for serial, name in sorted(
                                names.items(), key=lambda item: item[1].casefold()
                            )
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(CONF_ACTION): SelectSelector(
                    SelectSelectorConfig(
                        options=list(ACTIONS),
                        translation_key="schedule_action",
                        mode=SelectSelectorMode.LIST,
                    )
                ),
                vol.Required(CONF_TIME): TimeSelector(),
                vol.Required(CONF_WEEKDAYS, default=list(WEEKDAYS)): SelectSelector(
                    SelectSelectorConfig(
                        options=list(WEEKDAYS),
                        translation_key="weekdays",
                        multiple=True,
                        mode=SelectSelectorMode.LIST,
                    )
                ),
                vol.Required(CONF_ENABLED, default=True): BooleanSelector(),
            }
        )
        if user_input is None and replaces is not None:
            user_input = dict(replaces.data)
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )
