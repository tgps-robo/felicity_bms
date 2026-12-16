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
    *[description(key, diagnostic=True) for key in
      ("current_raw", "register_48", "cell_count", "temperature_count")],
]


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(BmsSensor(entry.runtime_data, entry.entry_id, battery, desc)
                       for battery in entry.data["batteries"] for desc in DESCRIPTIONS)


class BmsSensor(BmsEntity, SensorEntity):
    def __init__(self, coordinator, entry_id, battery, desc):
        super().__init__(coordinator, entry_id, battery, desc.key)
        self.entity_description = desc

    @property
    def native_value(self):
        if not self.available:
            return None
        return self.coordinator.data[self.slave].values.get(self.entity_description.key)
