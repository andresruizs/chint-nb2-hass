"""The CHINT NB2 integration."""

from homeassistant.components import mqtt
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr, issue_registry as ir

from .const import DOMAIN, MANUFACTURER
from .coordinator import ChintConfigEntry, ChintCoordinator
from .gateway import MODELS_WITH_MOBILE, GatewayConnectionError, GatewayPoint
from .schedules import async_remove_schedules
from .transport import async_subscribe

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.LOCK,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: ChintConfigEntry) -> bool:
    """Set up a gateway from a config entry."""
    if not await mqtt.async_wait_for_mqtt_client(hass):
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="mqtt_unavailable"
        )

    coordinator = ChintCoordinator(hass, entry)
    try:
        entry.async_on_unload(await async_subscribe(hass, coordinator.client))
    except GatewayConnectionError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="mqtt_unavailable"
        ) from err
    await coordinator.async_config_entry_first_refresh()

    values = coordinator.gateway_values
    mac = values.get(GatewayPoint.MAC)
    model = MODELS_WITH_MOBILE.get(coordinator.serial[:8], "SMG")
    gateway = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, coordinator.serial)},
        connections={(dr.CONNECTION_NETWORK_MAC, dr.format_mac(mac))}
        if isinstance(mac, str)
        else set(),
        manufacturer=MANUFACTURER,
        model=f"{model} Open Protocol Gateway",
        name=entry.title,
        serial_number=coordinator.serial,
        sw_version=_as_text(values.get(GatewayPoint.FIRMWARE)),
        hw_version=_as_text(values.get(GatewayPoint.HARDWARE)),
    )
    coordinator.gateway_device_id = gateway.id

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await coordinator.schedules.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ChintConfigEntry) -> bool:
    """Unload a config entry."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        ir.async_delete_issue(hass, DOMAIN, entry.runtime_data.issue_id)
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ChintConfigEntry) -> None:
    """Clean up when the user removes the gateway."""
    await async_remove_schedules(hass, entry)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ChintConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Allow deleting breakers that are no longer registered in the gateway.

    They are not deleted automatically because the gateway empties its list while
    it searches for breakers, and that would discard the settings of the user.
    """
    coordinator = entry.runtime_data
    serials = {serial for domain, serial in device.identifiers if domain == DOMAIN}
    if serials & (coordinator.registered | {coordinator.serial}):
        return False
    for serial in serials:
        coordinator.breakers.pop(serial, None)
    # Let the platforms forget its entities, in case the breaker comes back.
    coordinator.async_update_listeners()
    return True


def _as_text(value: float | str | None) -> str | None:
    """Return a version as text."""
    return None if value is None else str(value)
