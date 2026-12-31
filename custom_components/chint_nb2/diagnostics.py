"""Diagnostics for the CHINT NB2 integration."""

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_SERIAL
from .coordinator import ChintConfigEntry
from .gateway import GatewayPoint

TO_REDACT = {CONF_SERIAL, GatewayPoint.MAC.value, GatewayPoint.IP_ADDRESS.value}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ChintConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    return {
        "entry": {
            "data": async_redact_data(entry.data, TO_REDACT),
            "options": dict(entry.options),
        },
        "last_update_success": coordinator.last_update_success,
        "raw_values": coordinator.client.scale.raw,
        "gateway": async_redact_data(coordinator.gateway_values, TO_REDACT),
        "breakers": [
            {
                "model": breaker.model,
                "firmware": breaker.firmware,
                "hardware": breaker.hardware,
                "registered": breaker.serial in coordinator.registered,
                "online": breaker.online,
                "three_phase": breaker.three_phase,
                "values": dict(breaker.values),
                "schedules": coordinator.schedules.saved(breaker.serial),
            }
            for breaker in coordinator.breakers.values()
        ],
    }
