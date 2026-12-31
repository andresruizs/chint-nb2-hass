"""Tests for the network mode of the gateways with 4G."""

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.chint_nb2.const import CONF_SERIAL, DOMAIN

from .fake_gateway import FakeGateway

WL1SR = "0107011B47A400000003"
ENTITY = "select.smg_000003_network_mode"


@pytest.fixture
async def mobile_gateway(
    hass: HomeAssistant, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> FakeGateway:
    """Set up a gateway with 4G."""
    monkeypatch.setattr("tests.fake_gateway.GATEWAY", WL1SR)
    gateway.values.update(net_switch_config=2, mqtt_host_url="192.168.1.50")
    entry = MockConfigEntry(
        domain=DOMAIN, title="SMG 000003", unique_id=WL1SR, data={CONF_SERIAL: WL1SR}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return gateway


async def select(hass: HomeAssistant, option: str) -> None:
    """Choose a network mode."""
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": ENTITY, "option": option},
        blocking=True,
    )


async def test_network_mode(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    mobile_gateway: FakeGateway,
) -> None:
    """The network mode can be changed."""
    assert hass.states.get(ENTITY).state == "wifi_only"
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, WL1SR), hass.config_entries.async_entries(DOMAIN)[0].entry_id
    )
    assert device.model == "SMG-WL1SR Open Protocol Gateway"

    await select(hass, "wifi_with_mobile_backup")
    assert hass.states.get(ENTITY).state == "wifi_with_mobile_backup"
    assert (WL1SR, "net_switch_config", 1) in mobile_gateway.written


@pytest.mark.parametrize(
    ("host", "allowed"),
    [
        ("192.168.1.50", False),
        ("mqtt://10.0.0.2", False),
        ("100.64.0.1", False),
        ("homeassistant.local", False),
        ("broker", False),
        ("", False),
        (None, False),
        ("8.8.8.8", True),
        ("mqtt.example.com", True),
    ],
)
async def test_mobile_only(
    hass: HomeAssistant, mobile_gateway: FakeGateway, host: str | None, allowed: bool
) -> None:
    """Wi-Fi is not turned off if the gateway would lose its broker."""
    mobile_gateway.values["mqtt_host_url"] = host
    if allowed:
        await select(hass, "mobile_only")
        assert hass.states.get(ENTITY).state == "mobile_only"
        return
    with pytest.raises(ServiceValidationError) as err:
        await select(hass, "mobile_only")
    assert err.value.translation_key == "local_broker"
    assert hass.states.get(ENTITY).state == "wifi_only"
    assert not [key for _, key, _ in mobile_gateway.written if key.startswith("net")]


async def test_rejected(hass: HomeAssistant, mobile_gateway: FakeGateway) -> None:
    """The mode does not change if the gateway rejects it."""
    mobile_gateway.reject = True
    with pytest.raises(HomeAssistantError) as err:
        await select(hass, "wifi_with_mobile_backup")
    assert err.value.translation_key == "command_rejected"
    assert hass.states.get(ENTITY).state == "wifi_only"


async def test_without_mobile(
    hass: HomeAssistant, gateway: FakeGateway, config_entry: MockConfigEntry
) -> None:
    """The other gateways accept the modes too, but have no 4G."""
    gateway.values["net_switch_config"] = 2
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert not hass.states.async_all("select")
