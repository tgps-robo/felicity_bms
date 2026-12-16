"""Diagnostics omit gateway address and battery serial numbers."""

async def async_get_config_entry_diagnostics(hass, entry):
    coordinator = entry.runtime_data
    return {
        "mode": entry.data["mode"],
        "timeout": entry.data["timeout"],
        "poll_interval": coordinator.update_interval.total_seconds(),
        "last_update_success": coordinator.last_update_success,
        "batteries": {
            str(slave): {"available": coordinator.last_update_success and state.available,
                         "raw_0010_0035": state.raw, "values": state.values, "error": state.error}
            for slave, state in (coordinator.data or {}).items()
        },
    }
