"""Config flow for the CHINT NB2 integration."""

import re
from typing import Any, override

from homeassistant.components import mqtt
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_SCAN_INTERVAL, UnitOfTime
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
)
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo
import probatio as vol

from .const import (
    CONF_SERIAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .coordinator import ChintConfigEntry
from .gateway import GatewayError, serial_from_topic
from .transport import async_probe

SERIAL_PATTERN = re.compile(r"[0-9A-Z]{20}")
SERIAL_SCHEMA = vol.Schema({vol.Required(CONF_SERIAL): str})


def _title(serial: str) -> str:
    """Return the name of a gateway."""
    return f"SMG {serial[-6:]}"


class ChintConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a gateway."""

    VERSION = 1

    _serial: str

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ChintConfigEntry) -> ChintOptionsFlow:
        """Return the options flow."""
        return ChintOptionsFlow()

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
        """Handle a gateway added by its serial number."""
        return await self._async_step_serial("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the replacement of the gateway."""
        return await self._async_step_serial("reconfigure", user_input)

    async def _async_step_serial(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Ask for a serial number and check it."""
        if not await mqtt.async_wait_for_mqtt_client(self.hass):
            return self.async_abort(reason="mqtt_not_configured")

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
