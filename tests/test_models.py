"""Tests for the model information of the breakers."""

from typing import Any

import pytest

from custom_components.chint_nb2.gateway import Breaker, DeviceUpdate, parse_model


@pytest.mark.parametrize(
    ("code", "name", "residual", "rated_current"),
    [
        ("01040372", "NB2LE-40ZT C16", True, 16),
        ("01040373", "NB2LE-40ZT C20", True, 20),
        ("01040333", "NB2LE C20", True, 20),
        ("01040348", "NB2 C63", False, 63),
        (None, "NB2", None, None),
        ("NB2", "NB2", None, None),
        ("01040399", "NB2", None, None),
    ],
)
def test_parse_model(
    code: str | None,
    name: str,
    residual: bool | None,
    rated_current: int | None,
) -> None:
    """The model code tells the product and the rated current."""
    info = parse_model(code)
    assert info.name == name
    assert info.residual is residual
    assert info.rated_current == rated_current


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({}, None),
        ({"Id": 0, "LeakLife": 0}, None),
        ({"Id": 0.5}, True),
        ({"LeakLife": 1}, True),
    ],
)
def test_residual_without_a_known_model(
    values: dict[str, Any], expected: bool | None
) -> None:
    """An unknown model can still reveal its residual current protection."""
    breaker = Breaker("unknown")
    breaker.apply(DeviceUpdate("unknown", True, values))
    assert breaker.residual is expected


def test_known_model_ignores_zero_readings() -> None:
    """A known NB2LE keeps its protection even with no leakage right now."""
    breaker = Breaker("known", model="01040373")
    breaker.apply(DeviceUpdate("known", True, {"Id": 0, "LeakLife": 0}))
    assert breaker.residual is True
    assert breaker.model_name == "NB2LE-40ZT C20"
