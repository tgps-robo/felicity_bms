"""Fixtures for tests against actual Home Assistant."""
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.felicity_bms.protocol import BatteryInfo


@pytest.fixture(autouse=True)
def enable_custom(enable_custom_integrations):
    """Allow loading custom integration files."""


@pytest.fixture
def settings():
    return {"host": "192.0.2.10", "port": 8899, "mode": "felicity_rtu", "slave_1": 1, "slave_2": 2, "timeout": 3}


@pytest.fixture
def client():
    api = AsyncMock()

    async def battery(slave, expected_serial=None):
        return BatteryInfo(), {
            "soc": 75, "voltage": 26.4, "current": -12.3, 
            **{f"cell_voltage_{i}": 3.3 for i in range(1, 9)},
        }, [0] * 38

    api.battery.side_effect = battery
    api.cycles.side_effect = lambda slave: {1: 11, 2: 14}[slave]
    api.serial_number.side_effect = lambda slave: f"{slave:018d}"
    with patch("custom_components.felicity_bms.config_flow.BmsClient", return_value=api), patch(
        "custom_components.felicity_bms.coordinator.BmsClient", return_value=api
    ):
        yield api

