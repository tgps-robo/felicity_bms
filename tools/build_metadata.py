"""Generate bundled translations and release metadata."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components/felicity_bms"

def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

write(COMPONENT / "manifest.json", {
    "domain": "felicity_bms", "name": "Felicity BMS", "codeowners": ["@tgps-robo"],
    "config_flow": True, "documentation": "https://github.com/tgps-robo/felicity_bms",
    "integration_type": "hub", "iot_class": "local_polling",
    "issue_tracker": "https://github.com/tgps-robo/felicity_bms/issues",
    "requirements": [], "version": "1.0.0a1",
})
write(ROOT / "hacs.json", {"name": "Felicity BMS", "homeassistant": "2026.3.0"})

names = {
    "voltage": ("Напруга акумулятора", "Battery voltage"),
    "current": ("Струм акумулятора", "Battery current"),
    "power": ("Потужність акумулятора", "Battery power"),
    "soc": ("Рівень заряду", "State of charge"),
    "soh": ("Стан здоров’я", "State of health"),
    "cycles": ("Кількість циклів", "Cycle count"),
    "ambient_temperature": ("Температура довкілля", "Ambient temperature"),
    "temperature_max": ("Найвища температура", "Maximum temperature"),
    "temperature_min": ("Найнижча температура", "Minimum temperature"),
    "cell_voltage_delta": ("Різниця напруг комірок", "Cell voltage difference"),
    "cell_voltage_sum": ("Сума напруг комірок", "Sum of cell voltages"),
    "charged_energy": ("Накопичена енергія заряду", "Cumulative charged energy"),
    "discharged_energy": ("Накопичена енергія розряду", "Cumulative discharged energy"),
    "charged_capacity": ("Накопичений заряд", "Cumulative charged capacity"),
    "discharged_capacity": ("Накопичений розряд", "Cumulative discharged capacity"),
    "charge_voltage_limit": ("Рекомендована напруга заряду", "Recommended charge voltage"),
    "discharge_voltage_limit": ("Напруга відсікання розряду", "Discharge cutoff voltage"),
    "charge_current_limit": ("Рекомендований струм заряду", "Recommended charge current"),
    "discharge_current_limit": ("Рекомендований струм розряду", "Recommended discharge current"),
    "mode": ("Режим роботи", "Operating mode"),
    "flags": ("Прапорці стану BMS", "BMS status flags"),
    "fault_code": ("Код несправності", "Fault code"),
    "fault_flags": ("Прапорці несправностей", "Fault flags"),
    "alarm_flags": ("Прапорці попереджень", "Alarm flags"),
    "charge_time": ("Час заряду", "Charge time"),
    "discharge_time": ("Час розряду", "Discharge time"),
    "runtime": ("Час роботи", "Runtime"),
}
for i in range(1, 9):
    names[f"cell_voltage_{i}"] = (f"Напруга комірки {i}", f"Cell {i} voltage")
    names[f"cell_temperature_{i}"] = (f"Температурний канал {i}", f"Temperature channel {i}")

fields = {
    "host": ("IP-адреса або ім’я шлюзу", "Gateway IP address or hostname"),
    "port": ("TCP-порт", "TCP port"),
    "mode": ("Режим передавання", "Transport mode"),
    "slave_1": ("Адреса першої BMS", "First BMS address"),
    "slave_2": ("Адреса другої BMS", "Second BMS address"),
    "timeout": ("Час очікування відповіді, с", "Response timeout, seconds"),
}
details = {
    "host": ("Адреса USR-DR164 у вашій локальній мережі.", "USR-DR164 address on your local network."),
    "port": ("Порт Socket A у режимі TCP Server. Значення 8899 є прикладом — звірте зі шлюзом.", "Socket A TCP Server port. 8899 is a suggested value; match your gateway."),
    "mode": ("Оберіть режим, налаштований у USR-DR164: прозора передача або перетворення Modbus.", "Match transparent forwarding or Modbus conversion in the gateway."),
    "slave_1": ("Фактична адреса першої батареї, перевірена в EDMS. Діапазон 1–247.", "Actual first battery address verified in EDMS, 1–247."),
    "slave_2": ("Фактична адреса другої батареї. Адреси мають відрізнятися.", "Actual second battery address. Addresses must differ."),
    "timeout": ("Зазвичай 3 секунди; збільште для повільного Wi-Fi. Діапазон 1–10.", "Usually 3 seconds; increase for slow Wi-Fi, range 1–10."),
}
errors = {
    "invalid_host": ("Вкажіть адресу шлюзу.", "Enter a gateway address."),
    "duplicate_address": ("Адреси двох BMS мають відрізнятися.", "The two BMS addresses must differ."),
    "unsupported_device": ("Пристрій відповідає, але його тип не відповідає BMS EDMS (48, 112 або 119).", "Device type is not an EDMS BMS (48, 112 or 119)."),
    "duplicate_battery": ("Обидві адреси повертають однаковий серійний номер. Перевірте адреси батарей.", "Both addresses returned the same serial number. Check battery addresses."),
    "cannot_connect": ("Не вдалося прочитати обидві BMS. Перевірте IP, порт, режим шлюзу, RS485, швидкість та адреси. Закрийте EDMS.", "Could not read both BMS devices. Check gateway, wiring, serial settings and addresses. Close EDMS."),
    "different_batteries": ("Серійні номери відрізняються від налаштованих батарей. Для заміни батарей видаліть інтеграцію та додайте її знову.", "Battery serials changed. To replace batteries, remove and add the integration again."),
}
mode_states = [
    ("power_on", "Увімкнення", "Power on"), ("standby", "Очікування", "Standby"),
    ("battery", "Режим батареї", "Battery mode"), ("discharging", "Розряд", "Discharging"),
    ("charging", "Заряд", "Charging"), ("low_power", "Низьке споживання", "Low power"),
    ("fault", "Несправність", "Fault"), ("shutdown", "Вимкнення", "Shutdown"),
    ("test", "Тестування", "Test"), ("upgrade", "Оновлення", "Upgrade"),
    ("soft_start", "Плавний пуск", "Soft start"), ("other", "Інший режим", "Other"),
]
for locale, idx in (("uk", 0), ("en", 1)):
    step = {
        "title": ("Підключення двох BMS Felicity", "Connect two Felicity BMS devices")[idx],
        "description": ("Дві батареї, по 8 комірок у кожній. Перед додаванням налаштуйте USR-DR164. Швидкість RS485 задається у шлюзі, а не тут.", "Two batteries with eight cells each. Configure USR-DR164 first. Set the RS485 baud rate on the gateway.")[idx],
        "data": {key: pair[idx] for key, pair in fields.items()},
        "data_description": {key: pair[idx] for key, pair in details.items()},
    }
    entity = {key: {"name": pair[idx]} for key, pair in names.items()}
    entity["mode"]["state"] = {key: (uk, en)[idx] for key, uk, en in mode_states}
    write(COMPONENT / f"translations/{locale}.json", {
        "title": "Felicity BMS",
        "config": {"step": {"user": step, "reconfigure": step},
                   "error": {key: pair[idx] for key, pair in errors.items()},
                   "abort": {"already_configured": ("Цей шлюз або батареї вже налаштовані.", "This gateway or these batteries are already configured.")[idx],
                             "reconfigure_successful": ("Налаштування оновлено.", "Configuration updated.")[idx]}},
        "selector": {"transport": {"options": {
            "rtu_over_tcp": ("Прозора передача RTU через TCP (Modbus OFF)", "Transparent RTU over TCP (Modbus OFF)")[idx],
            "modbus_tcp": ("Modbus TCP → RTU (Protocol Conversion)", "Modbus TCP to RTU (Protocol Conversion)")[idx],
        }}},
        "entity": {"sensor": entity},
    })
print("Metadata and uk/en translations generated")
