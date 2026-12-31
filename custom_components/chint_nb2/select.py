"""Select platform for the CHINT NB2 integration."""

from ipaddress import ip_address
from typing import override

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import ChintConfigEntry
from .entity import GatewayEntity
from .gateway import MODELS_WITH_MOBILE, GatewayPoint, NetworkMode, PointValue

PARALLEL_UPDATES = 1

NETWORK_MODE = SelectEntityDescription(
    key="network_mode",
    translation_key="network_mode",
    entity_category=EntityCategory.CONFIG,
    options=[mode.name.lower() for mode in NetworkMode],
)

_LOCAL_DOMAINS = (".local", ".lan", ".home", ".internal", ".localdomain", ".home.arpa")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ChintConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the selects."""
    coordinator = entry.runtime_data
    if (
        coordinator.serial[:8] in MODELS_WITH_MOBILE
        and GatewayPoint.NETWORK_MODE in coordinator.gateway_values
    ):
        async_add_entities([NetworkModeSelect(coordinator, NETWORK_MODE)])


def _is_on_internet(host: PointValue) -> bool:
    """Return if the address of a broker works from outside the local network."""
    if not isinstance(host, str):
        return False
    host = host.rpartition("://")[2].strip().lower()
    try:
        return ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith(_LOCAL_DOMAINS)


class NetworkModeSelect(GatewayEntity, SelectEntity):
    """How the gateway connects to the broker."""

    @property
    @override
    def current_option(self) -> str | None:
        """Return the network mode."""
        value = self.coordinator.gateway_values.get(GatewayPoint.NETWORK_MODE)
        try:
            return None if value is None else NetworkMode(int(value)).name.lower()
        except ValueError:
            return None

    @override
    async def async_select_option(self, option: str) -> None:
        """Set the network mode. The gateway applies it when it restarts.

        With 4G only it cannot reach a broker of the local network, and then the
        change can only be undone from the Wi-Fi of the gateway.
        """
        mode = NetworkMode[option.upper()]
        if mode is NetworkMode.MOBILE_ONLY:
            await self._async_check_broker()
        await self.coordinator.async_execute(
            self.coordinator.client.set_gateway_point(GatewayPoint.NETWORK_MODE, mode)
        )
        self.coordinator.gateway_values[GatewayPoint.NETWORK_MODE] = mode.value
        self.async_write_ha_state()

    async def _async_check_broker(self) -> None:
        """Raise if the gateway would lose its broker without Wi-Fi."""
        host: PointValue = None

        async def read() -> None:
            nonlocal host
            update = await self.coordinator.client.get_points(
                self.coordinator.serial, [GatewayPoint.BROKER_HOST]
            )
            host = update.values.get(GatewayPoint.BROKER_HOST)

        await self.coordinator.async_execute(read())
        if not _is_on_internet(host):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="local_broker"
            )
