"""Cached sensors for the confirmed Felicity low-register map."""
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory

from .entity import BmsEntity

PARALLEL_UPDATES = 0


def description(key, unit=None, device_class=None, *, diagnostic=False, enabled=True):
    return SensorEntityDescription(
        key=key, translation_key=key, native_unit_of_measurement=unit,
        device_class=device_class,
        suggested_display_precision=3 if device_class == SensorDeviceClass.VOLTAGE and unit == "V" else None,
        state_class=SensorStateClass.MEASUREMENT if unit else None,
        entity_category=EntityCategory.DIAGNOSTIC if diagnostic else None,
        entity_registry_enabled_default=enabled,
    )


DESCRIPTIONS = [
    description("voltage", "V", SensorDeviceClass.VOLTAGE),
    description("current", "A", SensorDeviceClass.CURRENT),
    description("power", "W", SensorDeviceClass.POWER),
    description("soc", "%", SensorDeviceClass.BATTERY),
    description("cycles", diagnostic=True),
    description("capacity_estimated", "Ah"),
    description("temperature_max", "°C", SensorDeviceClass.TEMPERATURE),
    description("temperature_min", "°C", SensorDeviceClass.TEMPERATURE),
    description("cell_voltage_delta", "mV", SensorDeviceClass.VOLTAGE),
    description("cell_voltage_sum", "V", SensorDeviceClass.VOLTAGE, diagnostic=True),
    *[description(f"cell_voltage_{key}", "V", SensorDeviceClass.VOLTAGE)
      for key in ("min", "max", "mean")],
    *[description(f"cell_voltage_{i}", "V", SensorDeviceClass.VOLTAGE) for i in range(1, 9)],
    *[description(f"cell_temperature_{i}", "°C", SensorDeviceClass.TEMPERATURE, enabled=i <= 4)
      for i in range(1, 11)],
    *[description(key, diagnostic=True, enabled=False) for key in
      ("current_raw", "register_48", "cell_count", "temperature_count")],
]


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([
        entity
        for battery in entry.data["batteries"]
        for entity in [
            *(BmsSensor(entry.runtime_data, entry.entry_id, battery, desc) for desc in DESCRIPTIONS),
            BmsPollSensor(entry.runtime_data, entry.entry_id, battery),
        ]
    ])


class BmsSensor(BmsEntity, SensorEntity):
    def __init__(self, coordinator, entry_id, battery, desc):
        super().__init__(coordinator, entry_id, battery, desc.key)
        self.entity_description = desc

    @property
    def native_value(self):
        if not self.available:
            return None
        return self.coordinator.data[self.slave].values.get(self.entity_description.key)


class BmsPollSensor(BmsEntity, SensorEntity):
    """Timestamp and a live, consistent snapshot for the Lovelace card."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "last_poll"
    _unrecorded_attributes = frozenset({
        "voltage", "current", "soc", "capacity_estimated", "cycles", "cells", "temperatures", "gateway_id",
        "felicity_bms_card", "address", "serial_number",
    })

    def __init__(self, coordinator, entry_id, battery):
        super().__init__(coordinator, entry_id, battery, "last_poll")
        self._gateway_id = entry_id

    @property
    def available(self) -> bool:
        # Remain readable during a failed poll so the last successful time is visible.
        return True

    @property
    def native_value(self):
        state = (self.coordinator.data or {}).get(self.slave)
        return state.last_success if state else None

    @property
    def extra_state_attributes(self):
        state = (self.coordinator.data or {}).get(self.slave)
        online = bool(self.coordinator.last_update_success and state and state.available)
        values = state.values if online else {}
        count = values.get("temperature_count", 4)
        count = max(0, min(10, count)) if isinstance(count, int) else 4
        return {
            "felicity_bms_card": True,
            "gateway_id": self._gateway_id,
            "address": self.slave,
            "online": online,
            "serial_number": state.serial_number if online else None,
            "voltage": values.get("voltage"),
            "current": values.get("current"),
            "soc": values.get("soc"),
            "capacity_estimated": values.get("capacity_estimated"),
            "cycles": values.get("cycles"),
            "cells": [values.get(f"cell_voltage_{i}") for i in range(1, 9)],
            "temperatures": [values.get(f"cell_temperature_{i}") for i in range(1, count + 1)],
        }
