"""One coordinator and serialized transport per gateway."""
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, POLL_SECONDS
from .protocol import MODE, BmsClient, BmsError

_LOGGER = logging.getLogger(__name__)


@dataclass
class BatteryState:
    """A failed battery never exposes the previous successful sample."""
    values: dict = field(default_factory=dict)
    raw: list[int] = field(default_factory=list)
    available: bool = False
    error: str | None = None
    last_success: datetime | None = None


class BmsCoordinator(DataUpdateCoordinator[dict[int, BatteryState]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN,
                         update_interval=timedelta(seconds=entry.data.get("poll_interval", POLL_SECONDS)),
                         always_update=False)
        self.client = BmsClient(entry.data["host"], entry.data["port"], MODE, entry.data["timeout"])
        self.batteries = entry.data["batteries"]
        self._offline: set[int] = set()

    async def _async_update_data(self) -> dict[int, BatteryState]:
        result = {}
        for battery in self.batteries:
            slave = battery["slave"]
            try:
                _, values, raw = await self.client.battery(slave, battery.get("serial"))
            except BmsError as err:
                previous = (self.data or {}).get(slave)
                result[slave] = BatteryState(
                    error=str(err), last_success=previous.last_success if previous else None)
                if slave not in self._offline:
                    _LOGGER.warning("BMS address %s unavailable: %s", slave, err)
                    self._offline.add(slave)
            else:
                result[slave] = BatteryState(values, raw, True, last_success=datetime.now(UTC))
                if slave in self._offline:
                    _LOGGER.info("BMS address %s connection restored", slave)
                    self._offline.remove(slave)
        if not any(state.available for state in result.values()):
            raise UpdateFailed("Both configured BMS devices are unavailable")
        return result

