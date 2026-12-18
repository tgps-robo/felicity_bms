"""Read-only Felicity LPBF24200-M telemetry over transparent RS485/TCP."""
from __future__ import annotations

import asyncio
import struct
from dataclasses import dataclass

START_REGISTER = 16
REGISTER_COUNT = 38
EDMS_START_REGISTER = 0x1300
EDMS_REGISTER_COUNT = 32
EDMS_CYCLE_OFFSET = 13
EDMS_INFO_REGISTER = 0xF800
EDMS_INFO_COUNT = 16
MODE = "felicity_rtu"
IDLE_TIMEOUT = 0.4
MAX_REPLY = 4096


class BmsError(Exception):
    """Communication or protocol error."""


class UnsupportedDevice(BmsError):
    """Unexpected battery layout."""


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


def decode_reply(reply: bytes, slave: int, count: int) -> list[int]:
    """Accept only the requested Felicity frame, even in a combined TCP reply."""
    size = 6 + 2 * count
    header = struct.pack(">BBH", slave, 3, count)

    # The verified BMS 02 response is a single Felicity frame. Keep that path
    # strict; only address 01 was observed returning multiple protocol frames.
    if slave == 1:
        frames = [
            reply[i:i + size]
            for i in range(len(reply) - size + 1)
            if reply[i:i + 4] == header
            and rtu_frame(reply[i:i + size - 2]) == reply[i:i + size]
        ]
        if len(frames) != 1:
            raise BmsError(f"Expected one valid Felicity frame, got {len(frames)}")
        reply = frames[0]

    if len(reply) == 5 and reply[:2] == bytes([slave, 0x83]):
        if rtu_frame(reply[:-2]) == reply:
            raise BmsError(f"BMS exception 0x{reply[2]:02X}")
    if len(reply) != size or reply[:4] != header:
        raise BmsError("Unexpected Felicity reply address, function, count or length")
    if rtu_frame(reply[:-2]) != reply:
        raise BmsError("Invalid Felicity CRC")
    return list(struct.unpack(f">{count}H", reply[4:-2]))


def decode_edms_reply(reply: bytes, slave: int, count: int) -> list[int]:
    """Extract the standard RTU response seen in the recorded EDMS exchange."""
    size = 5 + 2 * count
    header = bytes([slave, 3, 2 * count])
    frames = [
        reply[i:i + size]
        for i in range(len(reply) - size + 1)
        if reply[i:i + 3] == header
        and rtu_frame(reply[i:i + size - 2]) == reply[i:i + size]
    ]
    if len(frames) != 1:
        raise BmsError(f"Expected one valid EDMS frame, got {len(frames)}")
    return list(struct.unpack(f">{count}H", frames[0][3:-2]))


def decode_cycles(words: list[int]) -> int:
    """Return the BMS cycle counter only for a plausible EDMS telemetry block."""
    if (len(words) != EDMS_REGISTER_COUNT or not 1500 <= words[6] <= 3500
            or not 0 <= words[11] <= 100 or not 0 <= words[12] <= 100
            or words[EDMS_CYCLE_OFFSET] == 0xFFFF):
        raise BmsError("Unexpected EDMS cycle telemetry")
    return words[EDMS_CYCLE_OFFSET]


def decode_serial(words: list[int]) -> str:
    """Read the decimal groups and SN length used by EDMS, preserving leading zeros."""
    if len(words) != EDMS_INFO_COUNT or words[0] not in (48, 112, 119):
        raise BmsError("Unexpected EDMS identification block")
    groups = words[4:9]
    # EDMS defaults to all five groups for firmware reporting a length below 14.
    length = words[9] if words[9] > 13 else 20
    if length > 20 or any(word > 9999 for word in groups):
        raise BmsError("Invalid EDMS serial format")
    serial = "".join(f"{word:04d}" for word in groups)[:length]
    if not serial.strip("0"):
        raise BmsError("Empty EDMS serial")
    return serial


def signed16(value: int) -> int:
    return value if value < 0x8000 else value - 0x10000


def decode_data(words: list[int]) -> dict[str, float | int | None]:
    """Decode the verified 38-word block; confirmed telemetry fields."""
    if len(words) != REGISTER_COUNT:
        raise BmsError("Invalid telemetry size")
    reg = dict(enumerate(words, START_REGISTER))
    if reg[16] != 8 or not 0 <= reg[37] <= 10:
        raise UnsupportedDevice("Expected eight cells and up to ten temperature channels")

    result: dict[str, float | int | None] = {}
    cells = [None if raw in (0, 0x7FFF, 0xFFFF) else raw / 1000 for raw in words[1:9]]
    for i, value in enumerate(cells, 1):
        result[f"cell_voltage_{i}"] = value
    if all(v is not None for v in cells):
        result["cell_voltage_min"] = min(cells)
        result["cell_voltage_max"] = max(cells)
        result["cell_voltage_mean"] = round(sum(cells) / 8, 4)
        result["cell_voltage_delta"] = round((max(cells) - min(cells)) * 1000, 1)
        result["cell_voltage_sum"] = round(sum(cells), 3)
    temperatures = []
    for i in range(10):
        raw = reg[38 + i]
        value = None if i >= reg[37] or raw in (0, 0x7FFF, 0xFFFF) else round(raw / 10 - 273.15, 2)
        result[f"cell_temperature_{i + 1}"] = value
        if value is not None:
            temperatures.append(value)
    result["temperature_min"] = min(temperatures) if temperatures else None
    result["temperature_max"] = max(temperatures) if temperatures else None
    result["voltage"] = None if reg[50] in (0, 0xFFFF) else reg[50] / 1000
    result["soc"] = reg[51] if 0 <= reg[51] <= 100 else None
    # Two directional magnitudes in deciamperes. Charge (48) was verified
    # against signed EDMS 0x1307 on both LPBF24200-M batteries during charging.
    # Preserve the established direction convention: discharge +, charge -.
    charge, discharge = reg[48], reg[49]
    # A high-bit/invalid magnitude must not become a spurious huge current.
    current_raw = discharge - charge if charge < 0x7FFF and discharge < 0x7FFF else None
    result["current_raw"] = current_raw
    result["current"] = current_raw / 10 if current_raw is not None else None
    result["power"] = (
        round(result["voltage"] * result["current"], 2)
        if result["voltage"] is not None and result["current"] is not None else None
    )
    # Full battery capacity validated; keep legacy sensor key for entity continuity.
    result["capacity_estimated"] = ((reg[52] << 16) | reg[53]) / 1000
    result["register_48"] = reg[48]
    result["cell_count"] = reg[16]
    result["temperature_count"] = reg[37]
    return result


@dataclass(frozen=True)
class BatteryInfo:
    """No serial or firmware is established by this telemetry block."""
    device_type: int | None = None
    subtype: int | None = None
    serial: str | None = None
    firmware: int | None = None


class BmsClient:
    """One TCP connection per gateway; strictly sequential read-only requests."""

    def __init__(self, host: str, port: int, mode: str = MODE, timeout: float = 3, delay: float = .5):
        if mode != MODE:
            raise ValueError("Gateway must use transparent Felicity RTU (ModBUS OFF)")
        self.host, self.port, self.mode = host, port, mode
        self.timeout, self.delay = timeout, delay
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()

    async def close(self) -> None:
        writer, self._writer, self._reader = self._writer, None, None
        if writer is not None:
            writer.close()
            try:
                async with asyncio.timeout(1):
                    await writer.wait_closed()
            except (OSError, TimeoutError):
                pass

    async def _receive(self) -> bytes:
        """Collect the TCP stream until an idle gap, as in the tested monitor."""
        data = bytearray()
        deadline = asyncio.get_running_loop().time() + self.timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                break
            try:
                async with asyncio.timeout(min(IDLE_TIMEOUT, remaining) if data else remaining):
                    chunk = await self._reader.read(MAX_REPLY)
            except TimeoutError:
                break
            if not chunk:
                raise BmsError("TCP disconnected")
            data.extend(chunk)
            if len(data) > MAX_REPLY:
                raise BmsError("Reply too large")
        if not data:
            raise BmsError("No response")
        return bytes(data)

    async def read(self, slave: int, start: int, count: int, *, edms: bool = False) -> list[int]:
        if not 1 <= slave <= 247 or not 1 <= count <= 125 or not 0 <= start <= 65535 or start + count > 65536:
            raise ValueError("Invalid read request")
        async with self._lock:
            try:
                if self._writer is None or self._writer.is_closing():
                    async with asyncio.timeout(self.timeout):
                        self._reader, self._writer = await asyncio.open_connection(self.host, self.port)
                    await asyncio.sleep(1)
                self._writer.write(rtu_frame(struct.pack(">BBHH", slave, 3, start, count)))
                async with asyncio.timeout(self.timeout):
                    await self._writer.drain()
                decoder = decode_edms_reply if edms else decode_reply
                return decoder(await self._receive(), slave, count)
            except asyncio.CancelledError:
                await self.close()
                raise
            except (OSError, TimeoutError, BmsError) as err:
                # A timeout or malformed response may leave late bytes on a TCP
                # stream. Discard the connection before polling another address.
                await self.close()
                raise BmsError(str(err) or type(err).__name__) from err
            finally:
                await asyncio.sleep(self.delay)

    async def battery(self, slave: int, expected_serial: str | None = None) -> tuple[BatteryInfo, dict, list[int]]:
        """Read the exact block confirmed by the Windows monitoring script.

        expected_serial is retained for compatibility with existing config entries;
        the new telemetry does not expose a serial, so address identity is used.
        """
        words = await self.read(slave, START_REGISTER, REGISTER_COUNT)
        return BatteryInfo(), decode_data(words), words

    async def cycles(self, slave: int) -> int:
        """Read the optional EDMS cycle counter without changing primary telemetry."""
        words = await self.read(slave, EDMS_START_REGISTER, EDMS_REGISTER_COUNT, edms=True)
        return decode_cycles(words)

    async def serial_number(self, slave: int) -> str:
        """Read identification separately from the primary Felicity telemetry."""
        words = await self.read(slave, EDMS_INFO_REGISTER, EDMS_INFO_COUNT, edms=True)
        return decode_serial(words)
