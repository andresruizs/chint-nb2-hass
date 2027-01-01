"""Tests for gateways that send raw values."""

from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.chint_nb2.gateway.models import PointScale

from .fake_gateway import SINGLE_PHASE, THREE_PHASE, FakeGateway, to_raw


@pytest.fixture
def raw_gateway(gateway: FakeGateway) -> FakeGateway:
    """Return a gateway that does not convert the values."""
    gateway.breakers = {k: to_raw(v) for k, v in gateway.breakers.items()}
    return gateway


@pytest.mark.usefixtures("enable_all_entities")
async def test_raw_values_are_converted(
    hass: HomeAssistant, raw_gateway: FakeGateway, setup_entry: MockConfigEntry
) -> None:
    """The entities show the same as with a gateway that converts."""
    assert raw_gateway.breakers[SINGLE_PHASE]["Ua"] == 21997
    for entity, state in {
        "sensor.nb2_000009_voltage": "219.97",
        "sensor.nb2_000009_current": "4.996",
        "sensor.nb2_000009_power": "1099.2",
        "sensor.nb2_000009_energy": "3.185",
        "sensor.nb2_000009_frequency": "50.04",
        "sensor.nb2_000009_power_factor": "0.99",
        "sensor.nb2_000009_temperature": "27",
        "sensor.nb2_000109_voltage_l2": "228.86",
    }.items():
        assert hass.states.get(entity).state == state

    raw_gateway.report(SINGLE_PHASE, Pt=2**32 - 5000)
    await hass.async_block_till_done()
    assert float(hass.states.get("sensor.nb2_000009_power").state) == -500


async def test_unknown_until_a_breaker_has_voltage(
    hass: HomeAssistant, gateway: FakeGateway, config_entry: MockConfigEntry
) -> None:
    """Noise of a dead circuit is not shown as if it were voltage."""
    for values in gateway.breakers.values():
        values.update(dict.fromkeys(("Ua", "Ub", "Uc", "Ia", "Fre", "Pt", "Pa"), 0))
        values.update(PFt=0, PFa=0, PFb=0, PFc=0, Pb=0, Pc=0, St=0, Qt=0)
    gateway.breakers[SINGLE_PHASE]["Ua"] = 300  # 3 V if raw
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.nb2_000009_voltage").state == STATE_UNKNOWN
    assert hass.states.get("sensor.nb2_000009_power").state == "0"
    assert hass.states.get("sensor.nb2_000009_energy").state == "3.185"

    gateway.report(THREE_PHASE, Ua=22701, Fre=5001)
    gateway.report(SINGLE_PHASE, Ua=300)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.nb2_000009_voltage").state == "3.0"


@pytest.mark.parametrize(
    ("values", "raw"),
    [
        ({"Ua": 22701}, True),
        ({"Fre": 5000}, True),
        ({"Fre": 50}, False),
        ({"Ua": 227.01}, False),
        ({"Ia": 0.5}, False),
        ({"Ua": 23000.0}, True),
        ({"Ua": 230}, None),
        ({"Ua": 0, "Fre": 0}, None),
        ({"Ua": None, "Fre": "x"}, None),
        ({"elec": 22701, "Life": 5000}, None),
        ({"Ua": 22701, "Fre": 50}, None),
    ],
)
def test_detection(values: dict[str, float | str | None], raw: bool | None) -> None:
    """Only values without a second reading decide."""
    scale = PointScale()
    scale.observe(values)
    assert scale.raw is raw
    scale.observe({"Fre": 5000})
    assert scale.raw is True
