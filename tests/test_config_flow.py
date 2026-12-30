"""Tests for the config flow."""

import asyncio
from typing import Any
from unittest.mock import patch

from homeassistant.components import mqtt
from homeassistant.config_entries import SOURCE_IGNORE, SOURCE_MQTT, SOURCE_USER
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.chint_nb2.const import CONF_SERIAL, DOMAIN

from .fake_gateway import GATEWAY, SINGLE_PHASE, FakeGateway

OTHER = "0107011547A400000002"


def discovery(topic: str, payload: str = "{}") -> MqttServiceInfo:
    """Return a discovered message."""
    return MqttServiceInfo(topic, payload, 0, False, "dev/gw/+/point/report", 0)


async def start(hass: HomeAssistant, step: str) -> Any:
    """Add a gateway by hand and choose an option of the menu."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["guide", "search", "serial"]
    return await choose(hass, result, step)


async def choose(hass: HomeAssistant, result: Any, step: str) -> Any:
    """Choose an option of a menu."""
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": step}
    )


def flows(hass: HomeAssistant) -> list[Any]:
    """Return the flows in progress."""
    return hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def discover(hass: HomeAssistant, gateway: FakeGateway) -> Any:
    """Publish reports until the gateway is discovered, as a real one does.

    The MQTT integration may not be listening yet when the first one arrives.
    """
    for _ in range(50):
        gateway.report(SINGLE_PHASE, swStat=1)
        await hass.async_block_till_done()
        if in_progress := flows(hass):
            (flow,) = in_progress
            return flow
        await asyncio.sleep(0.02)
    pytest.fail("The gateway was not discovered")


SHORT_SEARCH = patch("custom_components.chint_nb2.transport.SEARCH_TIMEOUT", 0.2)


async def test_serial(hass: HomeAssistant, gateway: FakeGateway) -> None:
    """A gateway can be added after fixing every error."""
    result = await start(hass, "serial")
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SERIAL: "123"}
    )
    assert result["errors"] == {CONF_SERIAL: "invalid_serial"}

    gateway.silent = True
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SERIAL: GATEWAY}
    )
    assert result["errors"] == {"base": "cannot_connect"}

    gateway.silent = False
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SERIAL: f" {GATEWAY.lower()} "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "SMG 000001"
    assert result["data"] == {CONF_SERIAL: GATEWAY}
    assert result["result"].unique_id == GATEWAY


async def test_user_already_configured(
    hass: HomeAssistant, gateway: FakeGateway, config_entry: MockConfigEntry
) -> None:
    """A gateway cannot be added twice."""
    result = await start(hass, "serial")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SERIAL: GATEWAY}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_user_without_mqtt(hass: HomeAssistant) -> None:
    """MQTT has to be configured first."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "mqtt_not_configured"
    assert "domain=mqtt" in result["description_placeholders"]["mqtt_url"]


async def test_guide(hass: HomeAssistant, gateway: FakeGateway) -> None:
    """The gateway is added when it appears after following the guide."""
    result = await start(hass, "guide")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "guide"
    assert result["description_placeholders"]["url"] == "http://192.168.4.1"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    await hass.async_block_till_done()
    assert not hass.config_entries.async_entries(DOMAIN)

    gateway.report(SINGLE_PHASE, swStat=1)
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "SMG 000001"
    assert result["data"] == {CONF_SERIAL: GATEWAY}
    assert result["result"].unique_id == GATEWAY
    # The same report also started a discovery.
    assert not flows(hass)


@pytest.mark.parametrize(
    ("data", "internal_url", "host", "port"),
    [
        ({"broker": "core-mosquitto", "port": 1883}, None, "192.168.1.5", "1883"),
        ({"broker": "localhost", "port": 1884}, None, "192.168.1.5", "1884"),
        ({"broker": "127.0.0.1"}, None, "192.168.1.5", "1883"),
        (
            {"broker": "core-mosquitto", "port": 1883},
            "http://192.168.1.9:8123",
            "192.168.1.9",
            "1883",
        ),
        (
            {"broker": "homeassistant.local", "port": 1883},
            "http://homeassistant.local:8123",
            "192.168.1.5",
            "1883",
        ),
        ({"broker": "192.168.1.7", "port": 1883}, None, "192.168.1.7", "1883"),
        (
            {"broker": "mqtt.example.com", "port": 8883, "certificate": "auto"},
            None,
            "mqtt.example.com",
            "1883",
        ),
        (
            {"broker": "192.168.1.7", "port": 9001, "transport": "websockets"},
            None,
            "192.168.1.7",
            "1883",
        ),
    ],
)
async def test_guide_broker(
    hass: HomeAssistant,
    data: dict[str, Any],
    internal_url: str | None,
    host: str,
    port: str,
) -> None:
    """The guide shows an address that the gateway can reach."""
    MockConfigEntry(domain=mqtt.DOMAIN, data=data).add_to_hass(hass)
    hass.config.internal_url = internal_url
    with (
        patch("homeassistant.components.mqtt.async_setup_entry", return_value=True),
        patch("homeassistant.components.mqtt.async_wait_for_mqtt_client"),
        patch(
            "homeassistant.components.network.async_get_source_ip",
            return_value="192.168.1.5",
        ),
    ):
        result = await start(hass, "guide")
    assert result["description_placeholders"]["host"] == host
    assert result["description_placeholders"]["port"] == port


async def test_search_discovered(hass: HomeAssistant, gateway: FakeGateway) -> None:
    """A gateway that was already discovered is added at once."""
    await discover(hass, gateway)

    result = await start(hass, "search")
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert not flows(hass)


async def test_search_ignored(hass: HomeAssistant, gateway: FakeGateway) -> None:
    """A gateway whose discovery was ignored can still be added."""
    MockConfigEntry(domain=DOMAIN, unique_id=GATEWAY, source=SOURCE_IGNORE).add_to_hass(
        hass
    )
    result = await start(hass, "search")
    gateway.report(SINGLE_PHASE, swStat=1)
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_search_not_found(hass: HomeAssistant, gateway: FakeGateway) -> None:
    """A gateway that does not answer is not added until it does."""
    gateway.silent = True
    with SHORT_SEARCH:
        result = await start(hass, "search")
        assert result["type"] is FlowResultType.SHOW_PROGRESS
        gateway.report(SINGLE_PHASE, swStat=1)
        await hass.async_block_till_done(wait_background_tasks=True)
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "not_found"
    assert result["menu_options"] == ["search", "guide", "serial"]

    gateway.silent = False
    result = await choose(hass, result, "search")
    gateway.report(SINGLE_PHASE, swStat=1)
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_search_skips_configured(
    hass: HomeAssistant, gateway: FakeGateway, config_entry: MockConfigEntry
) -> None:
    """The gateways that are already configured are not found again."""
    with SHORT_SEARCH:
        result = await start(hass, "search")
        gateway.report(SINGLE_PHASE, swStat=1)
        await hass.async_block_till_done(wait_background_tasks=True)
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["step_id"] == "not_found"


async def test_search_without_broker(hass: HomeAssistant, gateway: FakeGateway) -> None:
    """Losing the broker ends the search."""
    with patch(
        "custom_components.chint_nb2.transport.mqtt.async_subscribe",
        side_effect=HomeAssistantError,
    ):
        result = await start(hass, "search")
        await hass.async_block_till_done(wait_background_tasks=True)
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["step_id"] == "not_found"


async def test_close_search(hass: HomeAssistant, gateway: FakeGateway) -> None:
    """Closing the window stops the search."""
    result = await start(hass, "search")
    await hass.async_block_till_done()
    hass.config_entries.flow.async_abort(result["flow_id"])
    await hass.async_block_till_done(wait_background_tasks=True)
    flow = await discover(hass, gateway)
    assert flow["step_id"] == "confirm"


async def test_discovery(hass: HomeAssistant, gateway: FakeGateway) -> None:
    """A gateway that publishes a report is discovered by the MQTT integration."""
    flow = await discover(hass, gateway)
    assert flow["step_id"] == "confirm"

    gateway.silent = True
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    assert result["errors"] == {"base": "cannot_connect"}

    gateway.silent = False
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_SERIAL: GATEWAY}


@pytest.mark.parametrize(
    ("info", "reason"),
    [
        (discovery(f"dev/gw/{GATEWAY}/point/report"), "already_configured"),
        (discovery(f"dev/gw/{GATEWAY}/point/report", ""), "invalid_discovery_info"),
        (discovery("dev/gw/not-a-serial/point/report"), "invalid_discovery_info"),
    ],
)
async def test_discovery_aborts(
    hass: HomeAssistant,
    gateway: FakeGateway,
    config_entry: MockConfigEntry,
    info: MqttServiceInfo,
    reason: str,
) -> None:
    """Known gateways and other messages are ignored."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_MQTT}, data=info
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason


@pytest.mark.parametrize("expected_lingering_timers", [True])  # Of MQTT
@pytest.mark.parametrize(
    ("title", "new_title"), [("SMG 000001", "SMG 000002"), ("Garage", "Garage")]
)
async def test_reconfigure(
    hass: HomeAssistant,
    gateway: FakeGateway,
    config_entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
    title: str,
    new_title: str,
) -> None:
    """The gateway can be replaced, keeping a custom name."""
    hass.config_entries.async_update_entry(config_entry, title=title)
    monkeypatch.setattr("tests.fake_gateway.GATEWAY", OTHER)
    result = await config_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SERIAL: OTHER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data == {CONF_SERIAL: OTHER}
    assert config_entry.unique_id == OTHER
    assert config_entry.title == new_title


async def test_options(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    """The polling interval can be changed."""
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 60}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert setup_entry.options == {CONF_SCAN_INTERVAL: 60}
    assert setup_entry.runtime_data.update_interval.total_seconds() == 60
