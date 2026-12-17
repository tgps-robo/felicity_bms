"""Replay recorded telemetry and test persistent, fragmented TCP streams."""
import asyncio
import importlib.util
import json
import struct
import sys
import unittest
from pathlib import Path

path = Path(__file__).resolve().parents[1] / "custom_components/felicity_bms/protocol.py"
spec = importlib.util.spec_from_file_location("felicity_protocol_test", path)
protocol = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = protocol
spec.loader.exec_module(protocol)

# Captured Felicity telemetry, without the unrelated standard-Modbus reply
# (which may contain device identifiers). Synthetic prefix below exercises framing.
FRAME1 = bytes.fromhex(
    "01 03 00 26 00 08 0D D4 0D DD 0D DE 0D DA 0D E2 0D E3 0D E8 0E 05 "
    "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 "
    "00 04 0B 74 0B 74 0B 74 0B 74 00 00 00 00 00 00 00 00 00 00 00 00 "
    "00 03 00 00 6F 22 00 64 00 03 0D 40 E9 36"
)
FRAME2 = bytes.fromhex(
    "02 03 00 26 00 08 0D DD 0D D7 0D DB 0D E1 0D DB 0D E8 0D EF 0D F8 "
    "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 "
    "00 04 0B 74 0B 7E 0B 7E 0B 7E 00 00 00 00 00 00 00 00 00 00 00 00 "
    "00 04 00 00 6F 18 00 64 00 03 0D 40 44 81"
)
PREFIX = protocol.rtu_frame(bytes([1, 3, 76]) + bytes(76))
EDMS_WORDS = json.loads((Path(__file__).parent / "fixtures/edms_cycle_telemetry.json").read_text())
INFO_WORDS = [112, 2303, 0, 0, 12, 3456, 7890, 1234, 5600, 18, 0, 519, 0, 0, 0, 0]


def edms_frame(slave, words=None):
    if words is None:
        words = EDMS_WORDS[str(slave)]
    return protocol.rtu_frame(bytes([slave, 3, 64]) + struct.pack(">32H", *words))



class DecoderTests(unittest.TestCase):
    def test_crc_requests(self):
        self.assertEqual(protocol.crc16(b"123456789"), 0x4B37)
        for expected in ("010300100026c5d5", "020300100026c5e6"):
            data = bytes.fromhex(expected)
            self.assertEqual(protocol.rtu_frame(data[:-2]), data)

    def test_recorded_frames(self):
        for address, reply, voltage, delta in ((1, PREFIX + FRAME1, 28.45, 49), (2, FRAME2, 28.44, 33)):
            words = protocol.decode_reply(reply, address, 38)
            data = protocol.decode_data(words)
            self.assertEqual(data["voltage"], voltage)
            self.assertEqual(data["soc"], 100)
            self.assertEqual(data["cell_voltage_delta"], delta)
            self.assertEqual(data["capacity_estimated"], 200)
            self.assertEqual(data["cell_temperature_1"], 20.05)
            self.assertIsNone(data["cell_temperature_5"])

    def test_crc_and_size_rejection(self):
        for address, reply in [(1, PREFIX + FRAME1[:-1]), (2, FRAME2[:-1]), (2, FRAME2[:-1] + b"\0"),
                               (2, FRAME1), (2, PREFIX + FRAME2), (1, FRAME1 + FRAME1), (1, PREFIX)]:
            with self.subTest(address=address, size=len(reply)), self.assertRaises(protocol.BmsError):
                protocol.decode_reply(reply, address, 38)

    def test_recorded_edms_cycle_counters(self):
        for address, expected in ((1, 11), (2, 14)):
            other = protocol.rtu_frame(struct.pack(">BBH", address, 3, 32) + bytes(64))
            words = protocol.decode_edms_reply(other + edms_frame(address), address, 32)
            self.assertEqual(protocol.decode_cycles(words), expected)

    def test_edms_invalid_and_zero_cycles(self):
        frame = edms_frame(1)
        for reply in (frame[:-1], frame[:-1] + bytes([frame[-1] ^ 1]),
                      edms_frame(2), frame + frame, FRAME1):
            with self.assertRaises(protocol.BmsError):
                protocol.decode_edms_reply(reply, 1, 32)
        with self.assertRaises(protocol.BmsError):
            protocol.decode_cycles([0] * 32)
        words = list(EDMS_WORDS["1"])
        words[13] = 0
        self.assertEqual(protocol.decode_cycles(words), 0)
        words[13] = 0xFFFF
        with self.assertRaises(protocol.BmsError):
            protocol.decode_cycles(words)

    def test_edms_serial_format(self):
        words = INFO_WORDS.copy()
        self.assertEqual(protocol.decode_serial(words), "001234567890123456")
        words[9] = 0
        self.assertEqual(protocol.decode_serial(words), "00123456789012345600")
        for index, invalid in ((0, 0), (4, 10000), (9, 21)):
            words = INFO_WORDS.copy()
            words[index] = invalid
            with self.assertRaises(protocol.BmsError):
                protocol.decode_serial(words)
        words = INFO_WORDS.copy()
        words[4:9] = [0] * 5
        with self.assertRaises(protocol.BmsError):
            protocol.decode_serial(words)
        with self.assertRaises(protocol.BmsError):
            protocol.decode_serial(INFO_WORDS[:-1])

    def test_signed_unknown_and_missing(self):
        words = protocol.decode_reply(FRAME2, 2, 38)
        words[48 - 16] = 123
        words[49 - 16] = 0
        words[17 - 16] = 0x7FFF
        words[51 - 16] = 101
        values = protocol.decode_data(words)
        self.assertEqual(values["current"], -12.3)
        self.assertIsNone(values["cell_voltage_1"])
        self.assertIsNone(values.get("cell_voltage_delta"))
        self.assertIsNone(values["soc"])

    def test_charge_current_matches_edms_and_inverter(self):
        # Measured charge magnitudes from the two batteries, replayed in
        # CRC-valid synthetic frames. No device IDs or private gateway data.
        total = 0
        for slave, original, magnitude, millivolts, edms_current in (
            (1, FRAME1, 109, 26870, 65427),
            (2, FRAME2, 125, 26880, 65411),
        ):
            words = protocol.decode_reply(original, slave, 38)
            words[48 - 16], words[49 - 16], words[50 - 16] = magnitude, 0, millivolts
            reply = protocol.rtu_frame(struct.pack(">BBH", slave, 3, 38)
                                       + struct.pack(">38H", *words))
            if slave == 1:
                reply = PREFIX + reply
            data = protocol.decode_data(protocol.decode_reply(reply, slave, 38))
            self.assertEqual(data["current_raw"], -magnitude)
            self.assertEqual(data["current"], protocol.signed16(edms_current) / 10)
            self.assertEqual(data["voltage"], millivolts / 1000)
            self.assertEqual(data["power"], round(data["voltage"] * data["current"], 2))
            total += data["current"]
        self.assertAlmostEqual(total, -23.4)

    def test_discharge_zero_and_net_current(self):
        words = protocol.decode_reply(FRAME2, 2, 38)
        for charge, discharge, expected in ((0, 42, 4.2), (0, 0, 0), (25, 80, 5.5)):
            words[48 - 16], words[49 - 16] = charge, discharge
            data = protocol.decode_data(words)
            self.assertEqual(data["current"], expected)
            self.assertEqual(data["power"], round(data["voltage"] * expected, 2))

    def test_invalid_current_does_not_break_other_telemetry(self):
        words = protocol.decode_reply(FRAME2, 2, 38)
        for charge, discharge in ((0xFFFF, 0), (0, 0xFFFF), (0x7FFF, 1), (0, 0x8000)):
            words[48 - 16], words[49 - 16] = charge, discharge
            data = protocol.decode_data(words)
            self.assertIsNone(data["current_raw"])
            self.assertIsNone(data["current"])
            self.assertIsNone(data["power"])
            self.assertEqual(data["voltage"], 28.44)
            self.assertEqual(data["soc"], 100)

    def test_invalid_cell_count(self):
        words = protocol.decode_reply(FRAME2, 2, 38)
        words[0] = 16
        with self.assertRaises(protocol.UnsupportedDevice):
            protocol.decode_data(words)


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.connections = 0
        self.offline = set()
        self.edms_offline = set()
        self.serial_offline = set()
        self.edms_requests = []
        self.tasks = set()
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.client = protocol.BmsClient("127.0.0.1", self.port, timeout=.7, delay=0)

    async def asyncTearDown(self):
        await self.client.close()
        self.server.close()
        await self.server.wait_closed()
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    async def handle(self, reader, writer):
        self.connections += 1
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            while True:
                request = await reader.readexactly(8)
                slave, function, start, count = struct.unpack(">BBHH", request[:-2])
                self.assertEqual(request, protocol.rtu_frame(request[:-2]))
                if start == 0xF800:
                    self.assertEqual((function, count), (3, 16))
                    if slave in self.serial_offline:
                        continue
                    words = INFO_WORDS.copy()
                    words[8] = slave * 100
                    reply = protocol.rtu_frame(bytes([slave, 3, 32]) + struct.pack(">16H", *words))
                elif start == 0x1300:
                    self.assertEqual((function, start, count), (3, 0x1300, 32))
                    self.edms_requests.append(slave)
                    if slave in self.edms_offline:
                        continue
                    reply = edms_frame(slave)
                else:
                    self.assertEqual((function, start, count), (3, 16, 38))
                    self.requests.append(slave)
                    if slave in self.offline:
                        continue
                    reply = PREFIX + FRAME1 if slave == 1 else FRAME2
                for offset in range(0, len(reply), 7):
                    writer.write(reply[offset:offset + 7])
                    await writer.drain()
                    await asyncio.sleep(.001)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()
            self.tasks.discard(task)

    async def test_both_batteries_repeated_on_one_connection(self):
        for slave in (1, 2, 1, 2):
            _, values, raw = await self.client.battery(slave)
            self.assertEqual(values["voltage"], 28.45 if slave == 1 else 28.44)
            self.assertEqual(len(raw), 38)
        self.assertEqual(self.connections, 1)
        self.assertEqual(self.requests, [1, 2, 1, 2])

    async def test_timeout_then_other_battery_and_recovery(self):
        self.offline.add(1)
        with self.assertRaises(protocol.BmsError):
            await self.client.battery(1)
        self.assertIsNone(self.client._writer)
        self.assertEqual((await self.client.battery(2))[1]["voltage"], 28.44)
        self.offline.clear()
        self.assertEqual((await self.client.battery(1))[1]["voltage"], 28.45)

    async def test_parallel_callers_serialized(self):
        responses = await asyncio.gather(self.client.battery(1), self.client.battery(2))
        self.assertEqual([r[1]["voltage"] for r in responses], [28.45, 28.44])
        self.assertEqual(self.connections, 1)

    async def test_edms_cycles_and_primary_poll_use_same_connection(self):
        self.assertEqual((await self.client.battery(1))[1]["voltage"], 28.45)
        self.assertEqual((await self.client.battery(2))[1]["voltage"], 28.44)
        self.assertEqual(await self.client.cycles(1), 11)
        self.assertEqual(await self.client.cycles(2), 14)
        self.assertEqual((await self.client.battery(2))[1]["voltage"], 28.44)
        self.assertEqual(self.connections, 1)
        self.assertEqual(self.edms_requests, [1, 2])

    async def test_edms_timeout_does_not_break_primary_poll(self):
        self.edms_offline.add(1)
        with self.assertRaises(protocol.BmsError):
            await self.client.cycles(1)
        self.assertEqual(await self.client.cycles(2), 14)
        self.assertEqual((await self.client.battery(1))[1]["voltage"], 28.45)
        self.assertEqual((await self.client.battery(2))[1]["voltage"], 28.44)

    async def test_serial_read_timeout_and_recovery(self):
        self.serial_offline.add(1)
        with self.assertRaises(protocol.BmsError):
            await self.client.serial_number(1)
        self.assertEqual(await self.client.serial_number(2), "001234567890123402")
        self.assertEqual(await self.client.cycles(1), 11)
        self.serial_offline.clear()
        self.assertEqual(await self.client.serial_number(1), "001234567890123401")
        self.assertEqual((await self.client.battery(1))[1]["voltage"], 28.45)

    async def test_invalid_request(self):
        with self.assertRaises(ValueError):
            await self.client.read(0, 16, 38)
        self.assertEqual(self.connections, 0)


if __name__ == "__main__":
    unittest.main()
