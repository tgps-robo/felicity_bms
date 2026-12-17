"""Check configuration, sensor registry, recovery and unloading with Home Assistant."""
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.felicity_bms.const import DOMAIN
from custom_components.felicity_bms.diagnostics import async_get_config_entry_diagnostics
from custom_components.felicity_bms.protocol import BmsError, UnsupportedDevice
from custom_components.felicity_bms.sensor import DESCRIPTIONS


async def add(hass, settings):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.flow.async_configure(result["flow_id"], settings)


@pytest.mark.asyncio
async def test_setup_entities_partial_failure_recovery_unload(hass, settings, client):
    result = await add(hass, settings)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    assert len(coordinator.data) == 2
    assert len(dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)) == 2
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    cells = [e for e in entities if "_cell_voltage_" in e.unique_id and e.unique_id[-1].isdigit()]
    assert len(cells) == 16
    temps = [e for e in entities if "_cell_temperature_" in e.unique_id]
    assert len(temps) == 20
    assert sum(e.disabled_by is None for e in temps) == 8
    socs = {int(e.unique_id.split("_")[-2]): e for e in entities if e.unique_id.endswith("_soc")}
    assert hass.states.get(socs[1].entity_id).state == "75"
    polls = {int(e.unique_id.split("_")[-3]): e for e in entities if e.unique_id.endswith("_last_poll")}
    assert len(polls) == 2
    snapshots = {slave: hass.states.get(e.entity_id) for slave, e in polls.items()}
    assert all(s.attributes["online"] for s in snapshots.values())
    assert snapshots[1].attributes["cells"] == [3.3] * 8
    assert snapshots[2].attributes["voltage"] == 26.4
    assert all(s.attributes["current"] == -12.3 for s in snapshots.values())
    assert snapshots[1].attributes["cycles"] == 11
    assert snapshots[2].attributes["cycles"] == 14
    for slave, snapshot in snapshots.items():
        assert snapshot.attributes["serial_number"] == f"{slave:018d}"
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert all(f"{slave:018d}" not in str(diagnostics) for slave in snapshots)
    cycles = {int(e.unique_id.split("_")[-2]): e for e in entities if e.unique_id.endswith("_cycles")}
    assert hass.states.get(cycles[1].entity_id).state == "11"
    assert hass.states.get(cycles[2].entity_id).state == "14"
    old_time = snapshots[1].state
    original = client.battery.side_effect

    async def partial(slave, expected_serial=None):
        if slave == 1:
            raise BmsError("offline")
        return await original(slave, expected_serial)

    client.battery.side_effect = partial
    await coordinator.async_refresh()
    assert hass.states.get(socs[1].entity_id).state == "unavailable"
    assert hass.states.get(socs[2].entity_id).state == "75"
    failed = hass.states.get(polls[1].entity_id)
    assert failed.state == old_time
    assert not failed.attributes["online"]
    assert failed.attributes["serial_number"] is None
    assert failed.attributes["cycles"] is None
    assert failed.attributes["current"] is None
    assert failed.attributes["cells"] == [None] * 8
    assert hass.states.get(polls[2].entity_id).attributes["online"]
    client.battery.side_effect = BmsError("offline")
    await coordinator.async_refresh()
    assert all(hass.states.get(e.entity_id).state == "unavailable" for e in socs.values())
    assert all(not hass.states.get(e.entity_id).attributes["online"] for e in polls.values())
    assert hass.states.get(polls[1].entity_id).state == old_time
    client.battery.side_effect = original
    client.serial_number.side_effect = lambda slave: f"{slave + 10:018d}"
    await coordinator.async_refresh()
    assert hass.states.get(polls[1].entity_id).attributes["serial_number"] == f"{11:018d}"
    assert hass.states.get(polls[2].entity_id).attributes["serial_number"] == f"{12:018d}"
    assert all(hass.states.get(e.entity_id).state == "75" for e in socs.values())
    assert all(hass.states.get(e.entity_id).attributes["online"] for e in polls.values())
    assert await hass.config_entries.async_unload(entry.entry_id)
    client.close.assert_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("error,key", [(BmsError("offline"), "cannot_connect"),
                                      (UnsupportedDevice("other"), "unsupported_device")])
async def test_connection_errors(hass, settings, client, error, key):
    client.battery.side_effect = error
    result = await add(hass, settings)
    assert result["errors"] == {"base": key}
    client.close.assert_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("change,key,field", [({"host": " "}, "invalid_host", "host"),
                                            ({"slave_2": 1}, "duplicate_address", "base")])
async def test_invalid_settings(hass, settings, client, change, key, field):
    result = await add(hass, settings | change)
    assert result["errors"] == {field: key}
    client.battery.assert_not_awaited()


@pytest.mark.asyncio
async def test_duplicate_gateway(hass, settings, client):
    with patch("custom_components.felicity_bms.async_setup_entry", new=AsyncMock(return_value=True)):
        assert (await add(hass, settings))["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        assert (await add(hass, settings))["reason"] == "already_configured"


@pytest.mark.asyncio
async def test_reconfigure(hass, settings, client):
    result = await add(hass, settings)
    entry = result["result"]
    await hass.async_block_till_done()
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], settings | {"host": "192.0.2.11"})
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["host"] == "192.0.2.11"
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)


def test_voltage_display_precision():
    voltages = [desc for desc in DESCRIPTIONS if desc.native_unit_of_measurement == "V"]
    assert len(voltages) == 13
    assert all(desc.suggested_display_precision == 3 for desc in voltages)
    delta = next(desc for desc in DESCRIPTIONS if desc.key == "cell_voltage_delta")
    assert delta.native_unit_of_measurement == "mV"
    assert delta.suggested_display_precision is None


@pytest.mark.asyncio
async def test_poll_interval_default_and_reconfigure(hass, settings, client):
    result = await add(hass, settings)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval == timedelta(seconds=5)
    old_batteries = entry.data["batteries"]
    old_entry_id = entry.entry_id
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
    with patch("custom_components.felicity_bms.config_flow.validate", new=AsyncMock()) as probe:
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], settings | {"poll_interval": 30})
        assert result["reason"] == "reconfigure_successful"
        probe.assert_not_awaited()
    await hass.async_block_till_done()
    assert entry.entry_id == old_entry_id
    assert entry.data["batteries"] == old_batteries
    assert entry.data["poll_interval"] == 30
    assert entry.runtime_data.update_interval == timedelta(seconds=30)
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_configure_custom_poll_interval(hass, settings, client):
    result = await add(hass, settings | {"poll_interval": 60})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval == timedelta(seconds=60)
    assert await hass.config_entries.async_unload(entry.entry_id)

@pytest.mark.asyncio
async def test_last_poll_updates_even_if_measurements_are_unchanged(hass, settings, client):
    result = await add(hass, settings)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    entries = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    polls = [e for e in entries if e.unique_id.endswith("_last_poll")]
    assert len(polls) == 2
    first = datetime(2026, 12, 16, 20, 0, tzinfo=UTC)
    second = first + timedelta(seconds=5)
    with patch("custom_components.felicity_bms.coordinator.datetime") as clock:
        for stamp in (first, second):
            clock.now.return_value = stamp
            await entry.runtime_data.async_refresh()
            for entity in polls:
                state = hass.states.get(entity.entity_id)
                assert datetime.fromisoformat(state.state) == stamp
                assert state.attributes["online"]
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_optional_cycles_independent_cached_and_refreshed(hass, settings, client):
    def optional_read(slave):
        if slave == 2:
            raise BmsError("EDMS unsupported")
        return 0

    client.cycles.side_effect = optional_read
    client.serial_number.side_effect = [BmsError("no identification"), f"{2:018d}", f"{1:018d}"]
    result = await add(hass, settings)
    entry = result["result"]
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    assert all(state.available for state in coordinator.data.values())
    assert coordinator.data[1].values["cycles"] == 0
    assert coordinator.data[2].values["cycles"] is None
    assert coordinator.data[1].serial_number is None
    assert coordinator.data[2].serial_number == f"{2:018d}"
    assert client.cycles.await_count == 2
    await coordinator.async_refresh()
    assert client.cycles.await_count == 2
    assert client.serial_number.await_count == 2
    assert coordinator.data[1].values["cycles"] == 0
    coordinator._cycles_due = {1: 0, 2: 0}
    client.cycles.side_effect = lambda slave: {1: 12, 2: 15}[slave]
    await coordinator.async_refresh()
    assert client.cycles.await_count == 4
    assert client.serial_number.await_count == 3
    assert coordinator.data[1].serial_number == f"{1:018d}"
    assert coordinator.data[2].serial_number == f"{2:018d}"
    assert coordinator.data[1].values["cycles"] == 12
    assert coordinator.data[2].values["cycles"] == 15
    assert all(state.available for state in coordinator.data.values())
    assert await hass.config_entries.async_unload(entry.entry_id)
