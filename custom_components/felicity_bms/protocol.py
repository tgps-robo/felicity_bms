"""Read-only EDMS BMS protocol. No Home Assistant dependencies."""
from __future__ import annotations

import asyncio
import struct
from dataclasses import dataclass


class BmsError(Exception):
    """Communication or protocol error."""


class UnsupportedDevice(BmsError):
    """The responding device is not an EDMS BMS."""


class IdentityMismatch(BmsError):
    """A different battery now answers at a configured address."""


def crc16(data: bytes) -> int:
    """CRC-16/Modbus, reflected polynomial."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc


def rtu_frame(payload: bytes) -> bytes:
    return payload + struct.pack("<H", crc16(payload))


@dataclass(frozen=True)
class BatteryInfo:
    device_type: int
    subtype: int
    serial: str | None
    firmware: int


def decode_info(words: list[int]) -> BatteryInfo:
    if len(words) != 16:
        raise BmsError("Identification must contain 16 registers")
    if words[0] not in (48, 112, 119):
        raise UnsupportedDevice(f"Unsupported device type: {words[0]}")
    # EDMS StrReSNCode: decimal groups padded to four characters, NOT ASCII/hex.
    length = words[9] if words[9] > 13 else 20
    serial = None
    if 14 <= length <= 20 and any(words[4:9]) and all(x <= 9999 for x in words[4:9]):
        serial = "".join(f"{word:04d}" for word in words[4:9])[:length]
    return BatteryInfo(words[0], words[1], serial, words[11])


def decode_data(words: list[int], device_type: int) -> dict[str, float | int | None]:
    """Decode 74 words; publish only the eight configured cells."""
    if len(words) != 74 or device_type not in (48, 112, 119):
        raise BmsError("Invalid telemetry size or device type")
    result: dict[str, float | int | None] = {}
    # key, register offset, decimal exponent, signed
    fields = (
        ("mode", 1, 0, False), ("flags", 2, 0, False),
        ("fault_code", 3, 0, False), ("fault_flags", 4, 0, False),
        ("alarm_flags", 5, 0, False), ("voltage", 6, -2, False),
        ("current", 7, -1, True), ("ambient_temperature", 10, 0, True),
        ("soc", 11, 0, False), ("soh", 12, 0, False), ("cycles", 13, 0, False),
        ("charge_voltage_limit", 28, -2, False),
        ("discharge_voltage_limit", 29, -2, False),
        ("charge_current_limit", 30, -1, False),
        ("discharge_current_limit", 31, -1, False),
        ("cell_voltage_max_reported", 32, -3, False),
        ("cell_voltage_min_reported", 34, -3, False),
        ("temperature_max", 36, 0, True), ("temperature_min", 38, 0, True),
    )
    for key, offset, rate, signed in fields:
        raw = words[offset]
        if device_type == 119:
            rate = {6: -1, 7: -2, 36: -1, 38: -1}.get(offset, rate)
        if "temperature" in key and raw in (0x7FFF, 0x8000):
            result[key] = None
            continue
        if signed and raw >= 0x8000:
            raw -= 0x10000
        result[key] = round(raw * 10 ** rate, max(0, -rate))
    for key in ("soc", "soh"):
        if result[key] > 100:
            result[key] = None
    for key, offset, rate in (
        ("charged_capacity", 14, -2), ("charged_energy", 16, 0),
        ("charge_time", 18, 0), ("discharged_capacity", 20, -2),
        ("discharged_energy", 22, 0), ("discharge_time", 24, 0),
        ("runtime", 26, 0),
    ):
        raw = words[offset] | (words[offset + 1] << 16)
        result[key] = round(raw * 10 ** rate, max(0, -rate))
    cell_values = []
    for index in range(8):
        raw = words[42 + index]
        value = None if raw in (0, 0x7FFF, 0xFFFF) else round(raw / (100 if device_type == 119 else 1000), 3)
        result[f"cell_voltage_{index + 1}"] = value
        if value is not None:
            cell_values.append(value)
        raw_temp = words[58 + index]
        result[f"cell_temperature_{index + 1}"] = (
            None if raw_temp in (0x7FFF, 0x8000)
            else raw_temp - 65536 if raw_temp >= 32768 else raw_temp
        )
    complete = len(cell_values) == 8
    result["cell_voltage_delta"] = round((max(cell_values) - min(cell_values)) * 1000, 1) if complete else None
    result["cell_voltage_sum"] = round(sum(cell_values), 3) if complete else None
    result["power"] = round(result["voltage"] * result["current"], 2)
    return result


class BmsClient:
    """One serialized TCP connection for both batteries; function 03 only."""

    def __init__(self, host: str, port: int, mode: str, timeout: float = 3, delay: float = .2):
        if mode not in ("rtu_over_tcp", "modbus_tcp"):
            raise ValueError("Unknown transport")
        self.host, self.port, self.mode = host, port, mode
        self.timeout, self.delay = timeout, delay
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()
        self._transaction = 0

    async def close(self) -> None:
        """Drop transport, also after incomplete/invalid replies."""
        writer, self._writer, self._reader = self._writer, None, None
        if writer is not None:
            writer.close()
            try:
                async with asyncio.timeout(1):
                    await writer.wait_closed()
            except (OSError, TimeoutError):
                pass

    async def read(self, slave: int, start: int, count: int) -> list[int]:
        if not 1 <= slave <= 247 or not 1 <= count <= 125 or not 0 <= start <= 65535:
            raise ValueError("Invalid Modbus request")
        async with self._lock:
            try:
                async with asyncio.timeout(self.timeout):
                    if self._writer is None or self._writer.is_closing():
                        self._reader, self._writer = await asyncio.open_connection(self.host, self.port)
                    pdu = struct.pack(">BHH", 3, start, count)
                    if self.mode == "rtu_over_tcp":
                        payload = bytes([slave]) + pdu
                        self._writer.write(rtu_frame(payload))
                    else:
                        self._transaction = (self._transaction + 1) & 0xFFFF
                        self._writer.write(struct.pack(">HHHB", self._transaction, 0, 6, slave) + pdu)
                    await self._writer.drain()
                    if self.mode == "rtu_over_tcp":
                        head = await self._reader.readexactly(3)
                        if head[0] != slave or head[1] not in (3, 0x83):
                            raise BmsError("Unexpected RTU address/function")
                        if head[1] == 3 and head[2] != 2 * count:
                            raise BmsError("Unexpected RTU byte count")
                        tail = await self._reader.readexactly(2 if head[1] == 0x83 else head[2] + 2)
                        reply = head + tail
                        if crc16(reply[:-2]) != int.from_bytes(reply[-2:], "little"):
                            raise BmsError("Invalid RTU CRC")
                        response = reply[1:-2]
                    else:
                        head = await self._reader.readexactly(7)
                        transaction, protocol, length, unit = struct.unpack(">HHHB", head)
                        if transaction != self._transaction or protocol != 0 or unit != slave or not 3 <= length <= 253:
                            raise BmsError("Invalid Modbus TCP header")
                        response = await self._reader.readexactly(length - 1)
                    if response[0] == 0x83:
                        if len(response) != 2:
                            raise BmsError("Invalid exception length")
                        raise BmsError(f"Modbus exception {response[1]}")
                    if response[0] != 3 or len(response) != 2 + count * 2 or response[1] != count * 2:
                        raise BmsError("Unexpected response function/size")
                    return list(struct.unpack(">" + "H" * count, response[2:]))
            except asyncio.CancelledError:
                await self.close()
                raise
            except (OSError, TimeoutError, asyncio.IncompleteReadError, BmsError) as err:
                await self.close()
                raise BmsError(str(err) or type(err).__name__) from err
            finally:
                await asyncio.sleep(self.delay)

    async def battery(self, slave: int, expected_serial: str | None = None) -> tuple[BatteryInfo, dict, list[int]]:
        info = decode_info(await self.read(slave, 0xF800, 16))
        if expected_serial and info.serial != expected_serial:
            raise IdentityMismatch("Battery serial differs from configured device")
        # Actual EDMS capture: three reads of at most 32 words, same 74-word map.
        words = []
        for start, count in ((0x1300, 32), (0x1320, 32), (0x1340, 10)):
            words.extend(await self.read(slave, start, count))
        return info, decode_data(words, info.device_type), words

