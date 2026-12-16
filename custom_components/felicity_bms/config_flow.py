"""UI setup and gateway reconfiguration."""
from typing import Any

try:
    import probatio as vol
except ImportError:  # Home Assistant releases before the Probatio migration.
    import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
)

from .const import (
    DEFAULT_PORT,
    DEFAULT_TIMEOUT,
    DOMAIN,
    MAX_POLL_SECONDS,
    MIN_POLL_SECONDS,
    MODES,
    POLL_SECONDS,
)
from .protocol import BmsClient, BmsError, UnsupportedDevice


def schema(defaults: dict) -> vol.Schema:
    return vol.Schema({
        vol.Required("host", default=defaults.get("host", "")): str,
        vol.Required("port", default=defaults.get("port", DEFAULT_PORT)): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
        vol.Required("mode", default=MODES[0]): SelectSelector(
            SelectSelectorConfig(options=list(MODES), translation_key="transport")),
        vol.Required("slave_1", default=defaults.get("slave_1", 1)): NumberSelector(
            NumberSelectorConfig(min=1, max=247, step=1, mode=NumberSelectorMode.BOX)),
        vol.Required("slave_2", default=defaults.get("slave_2", 2)): NumberSelector(
            NumberSelectorConfig(min=1, max=247, step=1, mode=NumberSelectorMode.BOX)),
        vol.Required("timeout", default=defaults.get("timeout", DEFAULT_TIMEOUT)): vol.All(vol.Coerce(int), vol.Range(min=1, max=10)),
        vol.Required("poll_interval", default=defaults.get("poll_interval", POLL_SECONDS)): NumberSelector(
            NumberSelectorConfig(min=MIN_POLL_SECONDS, max=MAX_POLL_SECONDS, step=1,
                                 mode=NumberSelectorMode.BOX, unit_of_measurement="s")),
    })


async def validate(data: dict) -> list[dict]:
    """Require valid Felicity telemetry from both configured addresses."""
    client = BmsClient(data["host"], data["port"], data["mode"], data["timeout"])
    batteries = []
    try:
        for key in ("slave_1", "slave_2"):
            info, _, _ = await client.battery(data[key])
            batteries.append({"slave": data[key], "serial": info.serial,
                              "device_type": info.device_type, "subtype": info.subtype,
                              "firmware": info.firmware})
    finally:
        await client.close()
    return batteries


class FelicityConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure exactly two eight-cell batteries."""
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._step(user_input, False)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._step(user_input, True)

    async def _step(self, user_input: dict | None, reconfigure: bool) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry() if reconfigure else None
        defaults = dict(entry.data) if entry else {}
        errors = {}
        if user_input is not None:
            data = dict(user_input)
            data["mode"] = MODES[0]
            data["slave_1"] = int(data["slave_1"])
            data["slave_2"] = int(data["slave_2"])
            data["poll_interval"] = int(data.get("poll_interval", POLL_SECONDS))
            data["host"] = data["host"].strip().lower()
            defaults.update(data)
            if not data["host"]:
                errors["host"] = "invalid_host"
            elif data["slave_1"] == data["slave_2"]:
                errors["base"] = "duplicate_address"
            else:
                # One config entry owns a gateway, regardless of serial availability.
                for other in self._async_current_entries():
                    if entry and entry.entry_id == other.entry_id:
                        continue
                    if (other.data["host"], other.data["port"]) == (data["host"], data["port"]):
                        return self.async_abort(reason="already_configured")
                # An interval-only change needs no second connection to the RS485 bus.
                if entry and all(entry.data.get(key) == data[key] for key in
                                 ("host", "port", "mode", "slave_1", "slave_2", "timeout")):
                    return self.async_update_reload_and_abort(entry, data={**entry.data, **data})
                try:
                    batteries = await validate(data)
                except UnsupportedDevice:
                    errors["base"] = "unsupported_device"
                except BmsError:
                    errors["base"] = "cannot_connect"
                else:
                    if entry:
                        # Preserve registry identity for unchanged configured addresses.
                        # The low-register protocol cannot independently verify serials.
                        previous = {b["slave"]: b for b in entry.data["batteries"]}
                        if set(previous) != {b["slave"] for b in batteries}:
                            errors["base"] = "different_batteries"
                        else:
                            for battery in batteries:
                                battery["serial"] = previous[battery["slave"]].get("serial")
                            return self.async_update_reload_and_abort(entry, data={**data, "batteries": batteries})
                    else:
                        return self.async_create_entry(title="Felicity BMS (2 × 8)", data={**data, "batteries": batteries})
        return self.async_show_form(step_id="reconfigure" if reconfigure else "user", data_schema=schema(defaults), errors=errors)

