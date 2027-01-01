"""Tests for setup, updates and devices."""

from datetime import timedelta
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant.typing import (
    MqttMockHAClient,
    WebSocketGenerator,
)

from custom_components.chint_nb2.const import DOMAIN

from .fake_gateway import (
    GATEWAY,
    SINGLE_PHASE,
    SINGLE_PHASE_VALUES,
    THREE_PHASE,
    FakeGateway,
)

SWITCH = "switch.nb2_000009"


async def poll(hass: HomeAssistant) -> None:
    """Run the next periodic update."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_devices(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """The gateway and its breakers are devices."""
    devices = {
        device.serial_number: device
        for device in dr.async_entries_for_config_entry(
            device_registry, setup_entry.entry_id
        )
    }
    assert devices.keys() == {GATEWAY, SINGLE_PHASE, THREE_PHASE}
    assert devices[GATEWAY].sw_version == "V1.3.0"
    assert devices[SINGLE_PHASE].via_device_id == devices[GATEWAY].id
    assert devices[SINGLE_PHASE].model == "NB2LE-40ZT C16"
    assert devices[SINGLE_PHASE].model_id == "01040372"
    assert devices[THREE_PHASE].model == "NB2 C63"
    assert devices[THREE_PHASE].model_id == "01040348"


async def test_clock_is_set_and_secrets_are_never_read(
    setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """Only the clock is written on start, and passwords are not requested."""
    assert gateway.written == [
        (SINGLE_PHASE, "CaliTime", 1),
        (THREE_PHASE, "CaliTime", 1),
    ]
    requested = {key for _, keys in gateway.read for key in keys}
    assert not requested & {"mqtt_passwd", "wifi_sta_pwd"}


async def test_unload(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    """The entry can be unloaded."""
    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    assert setup_entry.state is ConfigEntryState.NOT_LOADED


async def test_retry_if_gateway_is_silent(
    hass: HomeAssistant, gateway: FakeGateway, config_entry: MockConfigEntry
) -> None:
    """Setup is retried if the gateway does not answer."""
    gateway.silent = True
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_retry_without_mqtt(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Setup is retried if MQTT is not configured."""
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


@pytest.mark.parametrize("root", ["point", "report"])
async def test_push(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway, root: str
) -> None:
    """Reports update the state, with either of the documented formats."""
    assert hass.states.get(SWITCH).state == "on"
    gateway.report(SINGLE_PHASE, root, swStat=0)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == "off"


async def test_invalid_messages_are_ignored(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """Messages that do not follow the protocol do no harm."""
    for body in (
        "not json",
        "[]",
        {},
        {"point": {"devs": [None, {"did": 1}, {"did": SINGLE_PHASE, "points": 3}]}},
        {"point": {"devs": [{"did": SINGLE_PHASE, "points": [1, {"k": None}]}]}},
    ):
        gateway.send("point/report", body)
    gateway.send("point/getack", {"msgid": "1", "point": {}})
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == "on"


async def test_gateway_lost_and_recovered(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    gateway: FakeGateway,
) -> None:
    """Entities are unavailable while the gateway does not answer."""
    gateway.silent = True
    await poll(hass)
    assert hass.states.get(SWITCH).state == STATE_UNAVAILABLE

    # A report shows that the gateway is back, before the next periodic update
    gateway.silent = False
    gateway.report(SINGLE_PHASE, swStat=1)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(SWITCH).state == "on"


async def test_breaker_unreachable(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    gateway: FakeGateway,
) -> None:
    """A breaker that fails does not affect the others."""
    gateway.offline = {SINGLE_PHASE}
    await poll(hass)
    assert hass.states.get(SWITCH).state == STATE_UNAVAILABLE
    assert hass.states.get("switch.nb2_000109").state == "on"

    gateway.offline = set()
    gateway.silent_for = {THREE_PHASE}
    await poll(hass)
    assert hass.states.get(SWITCH).state == "on"
    assert hass.states.get("switch.nb2_000109").state == STATE_UNAVAILABLE


async def test_only_points_in_use_are_polled(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    gateway: FakeGateway,
) -> None:
    """Points of disabled entities do not load the bus."""
    gateway.read.clear()
    await poll(hass)
    keys = {
        key for serial, batch in gateway.read if serial == THREE_PHASE for key in batch
    }
    assert {"swStat", "error", "Ua", "Ub", "Pt", "elec"} <= keys
    assert not keys & {"Id", "Qt", "Pa"}
    single = {
        key for serial, batch in gateway.read if serial == SINGLE_PHASE for key in batch
    }
    assert {"Id", "LeakLife"} <= single


async def test_unknown_model_leakage_disabled_by_default(
    hass: HomeAssistant,
    gateway: FakeGateway,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Unknown models still offer leakage, but disabled until checked."""
    unknown = "01040399221204000088"
    gateway.breakers[unknown] = dict(SINGLE_PHASE_VALUES)
    gateway.registered.append(unknown)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    for key in ("leakage_current", "leakage_trips"):
        entity_id = f"sensor.nb2_000088_{key}"
        entry = entity_registry.async_get(entity_id)
        assert entry is not None
        assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
        assert hass.states.get(entity_id) is None


async def test_breaker_added_and_removed(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    setup_entry: MockConfigEntry,
    gateway: FakeGateway,
    device_registry: dr.DeviceRegistry,
) -> None:
    """New breakers appear by themselves and old ones can be deleted."""
    assert await async_setup_component(hass, "config", {})
    new = "01040372221204000077"
    gateway.breakers[new] = dict(SINGLE_PHASE_VALUES)
    gateway.registered.append(new)
    gateway.report(new, swStat=1)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("switch.nb2_000077").state == "on"

    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, new), setup_entry.entry_id
    )
    client = await hass_ws_client(hass)
    response = await client.remove_device(device.id)
    assert not response["success"]

    gateway.registered.remove(new)
    await poll(hass)
    assert hass.states.get("switch.nb2_000077").state == STATE_UNAVAILABLE
    response = await client.remove_device(device.id)
    assert response["success"]
    await hass.async_block_till_done()
    assert hass.states.get("switch.nb2_000077") is None

    gateway.registered.append(new)
    await poll(hass)
    assert hass.states.get("switch.nb2_000077").state == "on"


async def test_more_breakers_than_a_page(
    hass: HomeAssistant, gateway: FakeGateway, config_entry: MockConfigEntry
) -> None:
    """The whole list of breakers is read."""
    gateway.registered = [f"010403722212040000{i:02}" for i in range(16)]
    gateway.breakers = {s: dict(SINGLE_PHASE_VALUES) for s in gateway.registered}
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert len(hass.states.async_entity_ids("switch")) == 16


async def test_gateway_lists_itself(
    hass: HomeAssistant, gateway: FakeGateway, config_entry: MockConfigEntry
) -> None:
    """The gateway is not taken for one of its breakers."""
    gateway.registered.append(GATEWAY)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert set(config_entry.runtime_data.breakers) == {SINGLE_PHASE, THREE_PHASE}


async def test_issue_without_breakers(
    hass: HomeAssistant,
    gateway: FakeGateway,
    config_entry: MockConfigEntry,
    issue_registry: ir.IssueRegistry,
) -> None:
    """A gateway without breakers raises an issue until it finds them."""
    registered, gateway.registered = gateway.registered, []
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    issue = (DOMAIN, f"no_breakers_{config_entry.entry_id}")
    assert issue_registry.async_get_issue(*issue)

    gateway.registered = registered
    await poll(hass)
    assert issue_registry.async_get_issue(*issue) is None
    assert hass.states.get(SWITCH).state == "on"


async def test_gateway_without_own_data(
    hass: HomeAssistant, gateway: FakeGateway, config_entry: MockConfigEntry
) -> None:
    """A gateway that does not report its own data still works."""
    gateway.silent_for = {GATEWAY}
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == "on"


async def test_broker_lost(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    gateway: FakeGateway,
    mqtt_mock: MqttMockHAClient,
) -> None:
    """Entities are unavailable if requests cannot be published."""
    mqtt_mock.async_publish.side_effect = HomeAssistantError
    await poll(hass)
    assert hass.states.get(SWITCH).state == STATE_UNAVAILABLE


async def test_broker_does_not_confirm_subscriptions(
    hass: HomeAssistant, gateway: FakeGateway, config_entry: MockConfigEntry
) -> None:
    """Setup is retried if the broker is not connected."""
    with (
        patch("custom_components.chint_nb2.transport.SUBSCRIBE_TIMEOUT", 0),
        patch("homeassistant.components.mqtt.async_on_subscribe_done"),
    ):
        await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
