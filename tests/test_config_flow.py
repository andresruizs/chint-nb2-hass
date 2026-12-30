"""Tests for the config flow."""

from homeassistant.config_entries import SOURCE_MQTT, SOURCE_USER
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.chint_nb2.const import CONF_SERIAL, DOMAIN

from .fake_gateway import GATEWAY, SINGLE_PHASE, FakeGateway

OTHER = "0107011547A400000002"


def discovery(topic: str, payload: str = "{}") -> MqttServiceInfo:
    """Return a discovered message."""
    return MqttServiceInfo(topic, payload, 0, False, "dev/gw/+/point/report", 0)


async def test_user(hass: HomeAssistant, gateway: FakeGateway) -> None:
    """A gateway can be added after fixing every error."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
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
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data={CONF_SERIAL: GATEWAY}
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


async def test_discovery(hass: HomeAssistant, gateway: FakeGateway) -> None:
    """A gateway that publishes a report is discovered by the MQTT integration."""
    gateway.report(SINGLE_PHASE, swStat=1)
    await hass.async_block_till_done()
    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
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
