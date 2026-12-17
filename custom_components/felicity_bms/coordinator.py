"""One coordinator and serialized transport per gateway."""
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from time import monotonic

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, POLL_SECONDS
from .protocol import MODE, BmsClient, BmsError

_LOGGER = logging.getLogger(__name__)
CYCLES_POLL_SECONDS = 300


@dataclass
class BatteryState:
    """A failed battery never exposes the previous successful sample."""
    values: dict = field(default_factory=dict)
    raw: list[int] = field(default_factory=list)
    available: bool = False
    error: str | None = None
    last_success: datetime | None = None
    serial_number: str | None = None  # Keep identifiers out of diagnostic values and raw data.


class BmsCoordinator(DataUpdateCoordinator[dict[int, BatteryState]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN,
                         update_interval=timedelta(seconds=entry.data.get("poll_interval", POLL_SECONDS)),
                         always_update=False)
        self.client = BmsClient(entry.data["host"], entry.data["port"], MODE, entry.data["timeout"])
        self.batteries = entry.data["batteries"]
        self._offline: set[int] = set()
        self._cycles: dict[int, int | None] = {}
        self._cycles_due: dict[int, float] = {}
        self._serials: dict[int, str] = {}

    async def _async_update_data(self) -> dict[int, BatteryState]:
        result = {}
        for battery in self.batteries:
            slave = battery["slave"]
            try:
                _, values, raw = await self.client.battery(slave, battery.get("serial"))
            except BmsError as err:
                self._cycles.pop(slave, None)
                self._cycles_due.pop(slave, None)
                self._serials.pop(slave, None)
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
        # Preserve the primary two-battery poll. The slow-changing cycle counter
        # is read separately and never determines primary battery availability.
        for slave, state in result.items():
            if not state.available:
                continue
            if monotonic() >= self._cycles_due.get(slave, 0):
                try:
                    self._cycles[slave] = await self.client.cycles(slave)
                except BmsError as err:
                    self._cycles[slave] = None
                    _LOGGER.debug("Optional EDMS cycle read failed for BMS %s: %s", slave, err)
                # A successful identification is stable until this address goes offline.
                # Retry missing serials only on the slow schedule, even if cycles failed.
                if slave not in self._serials:
                    try:
                        self._serials[slave] = await self.client.serial_number(slave)
                    except BmsError as err:
                        _LOGGER.debug("Optional EDMS identification failed for BMS %s: %s", slave, err)
                self._cycles_due[slave] = monotonic() + CYCLES_POLL_SECONDS
            state.values["cycles"] = self._cycles.get(slave)
            state.serial_number = self._serials.get(slave)
        return result

