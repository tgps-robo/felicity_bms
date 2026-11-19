"""Shared device identity and per-battery availability."""
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import BmsCoordinator


class BmsEntity(CoordinatorEntity[BmsCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: BmsCoordinator, entry_id: str, battery: dict, key: str):
        super().__init__(coordinator)
        self.slave = battery["slave"]
        identity = battery.get("serial") or f"{entry_id}_{self.slave}"
        self._attr_unique_id = f"{identity}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, identity)}, manufacturer="Felicity Solar",
            model=f"8-cell BMS (type {battery['device_type']}, subtype {battery['subtype']})",
            name=f"Felicity BMS {self.slave}", serial_number=battery.get("serial"),
            sw_version=str(battery["firmware"]),
        )

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data[self.slave].available

