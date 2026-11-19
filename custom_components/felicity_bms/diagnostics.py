"""Diagnostics omit gateway address and battery serial numbers."""

async def async_get_config_entry_diagnostics(hass, entry):
    coordinator = entry.runtime_data
    return {
        "mode": entry.data["mode"],
        "timeout": entry.data["timeout"],
        "last_update_success": coordinator.last_update_success,
        "batteries": {
            str(slave): {"available": coordinator.last_update_success and state.available,
                         "raw_1300_1349": state.raw, "values": state.values}
            for slave, state in (coordinator.data or {}).items()
        },
    }
