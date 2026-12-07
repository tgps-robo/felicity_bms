"""Cached sensors; eight voltage channels per battery."""
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTime

from .entity import BmsEntity

PARALLEL_UPDATES = 0
MODE_OPTIONS = ["power_on", "standby", "battery", "discharging", "charging", "low_power",
                "fault", "shutdown", "test", "upgrade", "soft_start", "other"]


def description(key, unit=None, device_class=None, *, diagnostic=False, enabled=True, total=False):
    return SensorEntityDescription(
        key=key, translation_key=key, native_unit_of_measurement=unit,
        device_class=device_class,
        state_class=(SensorStateClass.TOTAL_INCREASING if total else SensorStateClass.MEASUREMENT) if unit else None,
        entity_category=EntityCategory.DIAGNOSTIC if diagnostic else None,
        entity_registry_enabled_default=enabled,
    )


DESCRIPTIONS = [
    description("voltage", "V", SensorDeviceClass.VOLTAGE),
    description("current", "A", SensorDeviceClass.CURRENT),
    description("power", "W", SensorDeviceClass.POWER),
    description("soc", "%", SensorDeviceClass.BATTERY),
    description("soh", "%"), description("cycles"),
    description("ambient_temperature", "°C", SensorDeviceClass.TEMPERATURE),
    description("temperature_max", "°C", SensorDeviceClass.TEMPERATURE),
    description("temperature_min", "°C", SensorDeviceClass.TEMPERATURE),
    description("cell_voltage_delta", "mV", SensorDeviceClass.VOLTAGE),
    description("cell_voltage_sum", "V", SensorDeviceClass.VOLTAGE, diagnostic=True),
    description("charged_energy", "Wh", SensorDeviceClass.ENERGY, total=True),
    description("discharged_energy", "Wh", SensorDeviceClass.ENERGY, total=True),
    description("charged_capacity", "Ah", total=True),
    description("discharged_capacity", "Ah", total=True),
    description("charge_voltage_limit", "V", SensorDeviceClass.VOLTAGE),
    description("discharge_voltage_limit", "V", SensorDeviceClass.VOLTAGE),
    description("charge_current_limit", "A", SensorDeviceClass.CURRENT),
    description("discharge_current_limit", "A", SensorDeviceClass.CURRENT),
    SensorEntityDescription(key="mode", translation_key="mode", device_class=SensorDeviceClass.ENUM, options=MODE_OPTIONS),
    *[description(key, diagnostic=True) for key in ("flags", "fault_code", "fault_flags", "alarm_flags")],
    *[description(key, UnitOfTime.SECONDS, SensorDeviceClass.DURATION, diagnostic=True, total=True)
      for key in ("charge_time", "discharge_time", "runtime")],
    *[description(f"cell_voltage_{i}", "V", SensorDeviceClass.VOLTAGE) for i in range(1, 9)],
    # Eight cells do not imply eight physical temperature probes. Opt-in only.
    *[description(f"cell_temperature_{i}", "°C", SensorDeviceClass.TEMPERATURE, enabled=False)
      for i in range(1, 9)],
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
        value = self.coordinator.data[self.slave].values.get(self.entity_description.key)
        if self.entity_description.key == "mode":
            return MODE_OPTIONS[int(value)] if value is not None and 0 <= value <= 10 else "other"
        return value

