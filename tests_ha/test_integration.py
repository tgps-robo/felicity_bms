"""Configuration, loading, sensors, outage isolation and unloading."""
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.felicity_bms.const import DOMAIN
from custom_components.felicity_bms.protocol import (
    BatteryInfo,
    BmsError,
    IdentityMismatch,
    UnsupportedDevice,
)


async def add(hass, settings):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.flow.async_configure(result["flow_id"], settings)


@pytest.mark.asyncio
async def test_setup_entities_partial_failure_recovery_unload(hass, settings, client):
    hass.config.language = "uk"
    result = await add(hass, settings)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    assert len(coordinator.data) == 2
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 2
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    cells = [e for e in entities if "_cell_voltage_" in e.unique_id and e.unique_id[-1].isdigit()]
    assert len(cells) == 16
    temps = [e for e in entities if "_cell_temperature_" in e.unique_id]
    assert len(temps) == 16
    assert all(e.disabled_by is not None for e in temps)
    socs = {int(e.unique_id.split("_")[0][-4:]): e for e in entities if e.unique_id.endswith("_soc")}
    assert hass.states.get(socs[1].entity_id).state == "75"
    assert "заряду" in hass.states.get(socs[1].entity_id).name.lower()
    original = client.battery.side_effect

    async def partial(slave, expected_serial=None):
        if slave == 2:
            raise BmsError("offline")
        return await original(slave, expected_serial)

    client.battery.side_effect = partial
    await coordinator.async_refresh()
    assert hass.states.get(socs[1].entity_id).state == "75"
    assert hass.states.get(socs[2].entity_id).state == "unavailable"
    client.battery.side_effect = BmsError("offline")
    await coordinator.async_refresh()
    assert all(hass.states.get(e.entity_id).state == "unavailable" for e in socs.values())
    client.battery.side_effect = original
    await coordinator.async_refresh()
    assert all(hass.states.get(e.entity_id).state == "75" for e in socs.values())
    assert await hass.config_entries.async_unload(entry.entry_id)
    client.close.assert_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("error,key", [(BmsError("offline"), "cannot_connect"),
                                      (UnsupportedDevice("other"), "unsupported_device"),
                                      (IdentityMismatch("same"), "duplicate_battery")])
async def test_connection_errors_and_recovery(hass, settings, client, error, key):
    original = client.battery.side_effect
    client.battery.side_effect = error
    with patch("custom_components.felicity_bms.async_setup_entry", new=AsyncMock(return_value=True)):
        result = await add(hass, settings)
        assert result["errors"] == {"base": key}
        client.close.assert_awaited()
        client.battery.side_effect = original
        result = await hass.config_entries.flow.async_configure(result["flow_id"], settings)
        assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.asyncio
@pytest.mark.parametrize("change,key,field", [({"host": " "}, "invalid_host", "host"),
                                            ({"slave_2": 1}, "duplicate_address", "base")])
async def test_invalid_settings(hass, settings, client, change, key, field):
    result = await add(hass, settings | change)
    assert result["errors"] == {field: key}
    client.battery.assert_not_awaited()


@pytest.mark.asyncio
async def test_duplicate_gateway_and_batteries(hass, settings, client):
    with patch("custom_components.felicity_bms.async_setup_entry", new=AsyncMock(return_value=True)):
        first = await add(hass, settings)
        assert first["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        result = await add(hass, settings)
        assert result["reason"] == "already_configured"
        result = await add(hass, settings | {"host": "192.0.2.11"})
        assert result["reason"] == "already_configured"


@pytest.mark.asyncio
async def test_duplicate_serial(hass, settings, client):
    client.battery.side_effect = None
    client.battery.return_value = BatteryInfo(112, 2400, "same", 1), {}, []
    result = await add(hass, settings)
    assert result["errors"] == {"base": "duplicate_battery"}


@pytest.mark.asyncio
async def test_no_serial_fallback(hass, settings, client):
    client.battery.side_effect = None
    client.battery.return_value = BatteryInfo(112, 2400, None, 1), {"soc": 60}, [0] * 74
    result = await add(hass, settings)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.unique_id is None
    assert len(dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)) == 2
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_reconfigure(hass, settings, client):
    result = await add(hass, settings)
    entry = result["result"]
    await hass.async_block_till_done()
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
    assert flow["step_id"] == "reconfigure"
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], settings | {"host": "192.0.2.11"})
    assert flow["type"] is FlowResultType.ABORT
    assert flow["reason"] == "reconfigure_successful"
    assert entry.data["host"] == "192.0.2.11"
    await hass.async_block_till_done()
    original = client.battery.side_effect

    async def changed(slave, expected_serial=None):
        _, values, raw = await original(slave)
        return BatteryInfo(112, 2400, f"new{slave}", 1), values, raw

    client.battery.side_effect = changed
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], settings)
    assert flow["errors"] == {"base": "different_batteries"}
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_setup_failure_closes_client(hass, settings, client):
    with patch("custom_components.felicity_bms.async_setup_entry", new=AsyncMock(return_value=True)):
        result = await add(hass, settings)
        await hass.async_block_till_done()
    client.battery.side_effect = BmsError("offline")
    # Use the public loader to put the entry into the setup-in-progress state.
    entry = result["result"]
    with patch("custom_components.felicity_bms.async_unload_entry", new=AsyncMock(return_value=True)):
        await hass.config_entries.async_unload(entry.entry_id)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    client.close.assert_awaited()


@pytest.mark.asyncio
async def test_diagnostics_redaction(hass, settings, client):
    from custom_components.felicity_bms.diagnostics import async_get_config_entry_diagnostics
    result = await add(hass, settings)
    entry = result["result"]
    await hass.async_block_till_done()
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert len(diagnostics["batteries"]) == 2
    assert "192.0.2.10" not in str(diagnostics)
    assert "2026111912345678" not in str(diagnostics)
    assert await hass.config_entries.async_unload(entry.entry_id)


def test_duration_native_unit_matches_recorded_counter():
    from homeassistant.const import UnitOfTime

    from custom_components.felicity_bms.sensor import DESCRIPTIONS

    durations = [d for d in DESCRIPTIONS if d.key in ("charge_time", "discharge_time", "runtime")]
    assert len(durations) == 3
    assert all(d.native_unit_of_measurement == UnitOfTime.SECONDS for d in durations)

