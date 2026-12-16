"""Felicity BMS over a local RS485 network gateway."""
from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import BmsCoordinator
from .protocol import MODE

type FelicityConfigEntry = ConfigEntry[BmsCoordinator]
PLATFORMS = [Platform.SENSOR]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Serve the bundled dashboard card once, even with multiple gateways."""
    if getattr(hass, "http", None) is not None:
        await hass.http.async_register_static_paths([StaticPathConfig(
            "/felicity_bms/felicity-bms-card.js",
            str(Path(__file__).parent / "frontend" / "felicity-bms-card.js"),
            cache_headers=False,
        )])
    return True


async def async_setup_entry(hass: HomeAssistant, entry: FelicityConfigEntry) -> bool:
    # Upgrade the previous transport selection to the new read-only protocol.
    # Physical gateway must be configured for transparent TCP (ModBUS OFF).
    if entry.data.get("mode") != MODE:
        hass.config_entries.async_update_entry(entry, data={**entry.data, "mode": MODE})
    coordinator = BmsCoordinator(hass, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await coordinator.client.close()
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: FelicityConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.client.close()
    return unloaded

