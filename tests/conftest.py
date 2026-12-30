"""Fixtures for the tests."""

from collections.abc import Generator
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_mqtt_message,
)
from pytest_homeassistant_custom_component.typing import MqttMockHAClient

from custom_components.chint_nb2.const import CONF_SERIAL, DOMAIN

from .fake_gateway import GATEWAY, FakeGateway


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from this repository."""


@pytest.fixture(autouse=True)
def fast_timeouts() -> Generator[None]:
    """Do not wait for real."""
    with (
        patch("custom_components.chint_nb2.coordinator.CONFIRM_DELAYS", (0, 0)),
        patch(
            "custom_components.chint_nb2.gateway.client.GatewayClient.__init__."
            "__kwdefaults__",
            {"request_timeout": 0.05},
        ),
    ):
        yield


@pytest.fixture(autouse=True)
def no_mqtt_periodic_timer() -> Generator[None]:
    """Stop MQTT from leaving a timer, so that only ours would be reported."""
    with patch("homeassistant.components.mqtt.client.MQTT._async_start_misc_periodic"):
        yield


@pytest.fixture
def enable_all_entities() -> Generator[None]:
    """Enable the entities that are disabled by default."""
    with patch(
        "homeassistant.helpers.entity.Entity.entity_registry_enabled_default", True
    ):
        yield


@pytest.fixture
def gateway(hass: HomeAssistant, mqtt_mock: MqttMockHAClient) -> FakeGateway:
    """Return a gateway connected to the broker."""
    fake = FakeGateway(
        lambda topic, payload: async_fire_mqtt_message(hass, topic, payload)
    )

    async def publish(topic: str, payload: str, *args: Any, **kwargs: Any) -> None:
        hass.loop.call_soon(fake.handle, topic, payload)

    mqtt_mock.async_publish.side_effect = publish
    return fake


@pytest.fixture
def config_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return the config entry of the gateway."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="SMG 000001",
        unique_id=GATEWAY,
        data={CONF_SERIAL: GATEWAY},
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def setup_entry(
    hass: HomeAssistant, gateway: FakeGateway, config_entry: MockConfigEntry
) -> MockConfigEntry:
    """Set up the integration."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry
