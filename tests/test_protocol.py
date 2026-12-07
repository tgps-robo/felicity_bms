"""Real local TCP simulator; no hardware or Home Assistant required."""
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


def info_words(slave=1, device_type=112):
    return [device_type, 2400, 1, 0, 2026, 1119, 1234, 5678, slave, 20, 0, 123, 0, 0, 0, 0]


def data_words():
    words = [0] * 74
    words[1], words[6], words[7], words[10], words[11], words[12] = 3, 2640, 0xFF85, 0xFFFB, 75, 99
    words[14], words[15] = 0x5678, 0x1234
    words[42:50] = list(range(3300, 3308))
    words[50:58] = [65535] * 8
    words[58:66] = [25, 26, 0, 0xFFFF, 0x7FFF, 0x8000, 30, 31]
    return words


class DecoderTests(unittest.TestCase):
    def test_crc_known_vectors(self):
        self.assertEqual(protocol.crc16(b"123456789"), 0x4B37)
        for request in ("01031300002ac091", "0103132a0020615e", "0103f80000107566"):
            data = bytes.fromhex(request)
            self.assertEqual(protocol.rtu_frame(data[:-2]), data)

    def test_signed_scaling_low_word_and_eight_cells(self):
        values = protocol.decode_data(data_words(), 112)
        self.assertEqual(values["voltage"], 26.4)
        self.assertEqual(values["current"], -12.3)
        self.assertEqual(values["ambient_temperature"], -5)
        self.assertEqual(values["charged_capacity"], 3054198.96)
        self.assertEqual(values["cell_voltage_delta"], 7)
        self.assertEqual(values["cell_voltage_sum"], 26.428)
        self.assertEqual(len([k for k in values if k.startswith("cell_voltage_") and k[-1].isdigit()]), 8)
        self.assertEqual(values["cell_temperature_3"], 0)
        self.assertEqual(values["cell_temperature_4"], -1)
        self.assertIsNone(values["cell_temperature_5"])
        self.assertIsNone(values["cell_temperature_6"])

    def test_hv_exceptions(self):
        words = data_words()
        words[36], words[38] = 253, 0xFFCE
        values = protocol.decode_data(words, 119)
        self.assertEqual(values["voltage"], 264)
        self.assertEqual(values["current"], -1.23)
        self.assertEqual(values["temperature_max"], 25.3)
        self.assertEqual(values["temperature_min"], -5)
        self.assertEqual(values["cell_voltage_1"], 33)

    def test_missing_cell_invalid_soc(self):
        words = data_words()
        words[42], words[11], words[12] = 0, 101, 65535
        values = protocol.decode_data(words, 48)
        for key in ("cell_voltage_1", "cell_voltage_delta", "cell_voltage_sum", "soc", "soh"):
            self.assertIsNone(values[key])

    def test_identification_decimal_serial(self):
        info = protocol.decode_info(info_words())
        self.assertEqual(info.serial, "20261119123456780001")
        words = info_words()
        words[9] = 16
        self.assertEqual(protocol.decode_info(words).serial, "2026111912345678")

    def test_invalid_serial_falls_back(self):
        words = info_words()
        words[4] = 65535
        self.assertIsNone(protocol.decode_info(words).serial)
        words[4:9] = [0] * 5
        self.assertIsNone(protocol.decode_info(words).serial)
        words = info_words()
        words[9] = 255
        self.assertIsNone(protocol.decode_info(words).serial)

    def test_bad_model_and_length(self):
        with self.assertRaises(protocol.UnsupportedDevice):
            protocol.decode_info(info_words(device_type=16))
        with self.assertRaises(protocol.BmsError):
            protocol.decode_info([])
        with self.assertRaises(protocol.BmsError):
            protocol.decode_data([], 112)

    def test_recorded_twin_telemetry(self):
        fixture = json.loads((Path(__file__).parent / "fixtures/twin_telemetry.json").read_text())
        for slave, expected_soc, expected_current, elapsed_counter in (("1", 97, 2.7, 31), ("2", 95, 3.4, 32)):
            sample = fixture[slave]
            first = protocol.decode_data(sample["first"], 112)
            last = protocol.decode_data(sample["last"], 112)
            self.assertEqual(first["voltage"], 26.5)
            self.assertEqual(first["soc"], expected_soc)
            self.assertEqual(first["current"], expected_current)
            self.assertEqual(first["cell_voltage_8"], 3.299)
            self.assertEqual(first["cell_voltage_delta"], 15)
            self.assertEqual([first[f"cell_temperature_{i}"] for i in range(1, 9)], [19] * 4 + [None] * 4)
            self.assertAlmostEqual(last["runtime"] - first["runtime"], sample["elapsed_seconds"], delta=1)
            self.assertEqual(last["discharge_time"] - first["discharge_time"], elapsed_counter)
            self.assertEqual(last["charge_time"], first["charge_time"])

    def test_recorded_absent_voltage_sentinel(self):
        words = data_words()
        words[42] = 0x7FFF
        values = protocol.decode_data(words, 112)
        self.assertIsNone(values["cell_voltage_1"])
        self.assertIsNone(values["cell_voltage_delta"])


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.mode = "rtu_over_tcp"
        self.fault = None
        self.requests = []
        self.connections = 0
        self.writers = set()
        self.tasks = set()
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.client = protocol.BmsClient("127.0.0.1", self.port, self.mode, timeout=.3, delay=0)

    async def asyncTearDown(self):
        await self.client.close()
        self.server.close()
        await self.server.wait_closed()
        for writer in list(self.writers):
            writer.close()
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    async def handle(self, reader, writer):
        self.connections += 1
        self.writers.add(writer)
        self.tasks.add(asyncio.current_task())
        try:
            while True:
                if self.mode == "rtu_over_tcp":
                    request = await reader.readexactly(8)
                    if protocol.rtu_frame(request[:-2]) != request:
                        raise AssertionError("Invalid client CRC")
                    slave, function, start, count = struct.unpack(">BBHH", request[:-2])
                else:
                    head = await reader.readexactly(7)
                    transaction, proto, length, slave = struct.unpack(">HHHB", head)
                    if proto != 0 or length != 6:
                        raise AssertionError("Invalid request MBAP")
                    function, start, count = struct.unpack(">BHH", await reader.readexactly(5))
                self.requests.append((slave, function, start, count))
                if function != 3:
                    raise AssertionError("Write operation attempted")
                fault = self.fault
                if fault == "timeout" or (fault == "slave2_offline" and slave == 2):
                    await reader.read()
                    return
                if start == 0xF800:
                    words = info_words(slave)
                else:
                    offset = start - 0x1300
                    words = data_words()[offset:offset + count]
                pdu = bytes([3, count * 2]) + struct.pack(">" + "H" * count, *words)
                if fault == "exception":
                    pdu = bytes([0x83, 2])
                if fault == "wrong_count":
                    pdu = bytes([3, 0])
                unit = slave + 1 if fault == "wrong_slave" else slave
                if self.mode == "rtu_over_tcp":
                    reply = protocol.rtu_frame(bytes([unit]) + pdu)
                    if fault == "crc":
                        reply = reply[:-1] + bytes([reply[-1] ^ 1])
                else:
                    tid = transaction + 1 if fault == "wrong_transaction" else transaction
                    reply = struct.pack(">HHHB", tid, 0, len(pdu) + 1, unit) + pdu
                if fault == "truncated":
                    writer.write(reply[:4])
                    await writer.drain()
                    return
                # Intentionally split MBAP/RTU headers and payloads across writes.
                for pos in range(0, len(reply), 3):
                    writer.write(reply[pos:pos + 3])
                    await writer.drain()
                    await asyncio.sleep(0)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()
            self.writers.discard(writer)
            self.tasks.discard(asyncio.current_task())

    async def test_two_rtu_batteries_single_connection(self):
        for slave in (1, 2):
            info, values, raw = await self.client.battery(slave)
            self.assertTrue(info.serial.endswith(f"{slave:04d}"))
            self.assertEqual(values["soc"], 75)
            self.assertEqual(len(raw), 74)
        self.assertEqual(self.connections, 1)
        self.assertEqual(self.requests, [(s, 3, a, n) for s in (1, 2) for a, n in ((0xF800, 16), (0x1300, 32), (0x1320, 32), (0x1340, 10))])

    async def test_modbus_tcp_two_batteries(self):
        self.mode = self.client.mode = "modbus_tcp"
        for slave in (1, 2):
            _, values, _ = await self.client.battery(slave)
            self.assertEqual(values["voltage"], 26.4)

    async def test_invalid_frames_reconnect(self):
        for fault in ("crc", "wrong_slave", "wrong_count", "exception", "truncated"):
            with self.subTest(fault=fault):
                self.fault = fault
                with self.assertRaises(protocol.BmsError):
                    await self.client.read(1, 0xF800, 16)
                self.assertIsNone(self.client._writer)
                self.fault = None
                self.assertEqual((await self.client.read(1, 0xF800, 16))[0], 112)

    async def test_tcp_transaction_and_exception_validation(self):
        self.mode = self.client.mode = "modbus_tcp"
        for fault in ("wrong_transaction", "wrong_slave", "exception", "wrong_count"):
            self.fault = fault
            with self.assertRaises(protocol.BmsError):
                await self.client.read(1, 0xF800, 16)
        self.fault = None
        self.assertEqual((await self.client.read(1, 0xF800, 16))[0], 112)

    async def test_offline_battery_does_not_poison_next_request(self):
        self.fault = "slave2_offline"
        with self.assertRaises(protocol.BmsError):
            await self.client.battery(2)
        _, values, _ = await self.client.battery(1)
        self.assertEqual(values["soc"], 75)
        self.fault = None
        await self.client.battery(2)

    async def test_serial_mismatch_rejected(self):
        with self.assertRaises(protocol.IdentityMismatch):
            await self.client.battery(1, "different_serial")
        self.assertEqual(len(self.requests), 1)

    async def test_cancel_closes_socket(self):
        self.fault = "timeout"
        task = asyncio.create_task(self.client.read(1, 0xF800, 16))
        while not self.requests:
            await asyncio.sleep(.001)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertIsNone(self.client._writer)

    async def test_parallel_callers_are_serialized(self):
        results = await asyncio.gather(*(self.client.read(s, 0xF800, 16) for s in (1, 2, 1, 2)))
        self.assertEqual([r[8] for r in results], [1, 2, 1, 2])
        self.assertEqual(self.connections, 1)

    async def test_invalid_request_does_not_connect(self):
        for args in ((0, 0, 1), (1, 0, 126), (1, -1, 1)):
            with self.assertRaises(ValueError):
                await self.client.read(*args)
        self.assertEqual(self.connections, 0)


if __name__ == "__main__":
    unittest.main()
