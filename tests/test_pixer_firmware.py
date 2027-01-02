import concurrent.futures
import hashlib
import io
import importlib.util
import socket
import sys
import tempfile
import time
import typing
import unittest
import unittest.mock
from pathlib import Path


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
SPEC = importlib.util.spec_from_file_location("pixer_firmware", ROOT / "pixer_firmware.py")
pixer_firmware = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(pixer_firmware)

# The app's firmware is proprietary and stays out of the repository.
STOCK_PATH = ROOT / "reverse" / "apktool" / "res" / "raw" / "pixer.bin"
# sha256 of the patched images whose disassembly was reviewed, by slot.
PATCHED_SHA256 = {
    2: "36318fd00427058c288c162c200ea6d3ff0c005d7628ed1b563ee4b9c9fe0f1c",
    3: "c49b634b2265012b4929659fa0ebbe3f1404ae9cd7b445ccc0012ba8bb447cec",
}
# The same entries without the stock image, which CI does not have.
PATCHES_SHA256 = "9f26ccad43700e521319b69023b03278e724ff64d2cf641fb0b77593b3787c92"
STOCK_VERSION = pixer_firmware.STOCK_VERSION.encode()


class PatchTests(unittest.TestCase):
    def test_refuses_an_image_that_is_not_stock(self):
        with self.assertRaises(pixer_firmware.pixer.PixerError):
            pixer_firmware.patch(bytes(pixer_firmware.STOCK_SIZE), 3)

    def test_patches_every_entry_on_a_synthetic_stock_image(self):
        synthetic = bytearray(pixer_firmware.STOCK_SIZE)
        for offset, stock_hex, _ in pixer_firmware.PATCHES:
            raw = bytes.fromhex(stock_hex)
            synthetic[offset : offset + len(raw)] = raw
        version = pixer_firmware.VERSION_OFFSET
        synthetic[version : version + len(STOCK_VERSION)] = STOCK_VERSION
        stock = bytes(synthetic)
        digest = hashlib.sha256(stock).hexdigest()
        with unittest.mock.patch.object(pixer_firmware, "STOCK_SHA256", digest):
            patched = pixer_firmware.patch(stock, 2)
        self.assertEqual(patched[version : version + len(STOCK_VERSION)], b"GBT_170206-1_PXV2")
        for slot in (1, 4, 10, 2.0, "3", True):
            with self.subTest(slot=slot), self.assertRaises(ValueError):
                pixer_firmware.patch(stock, slot)
        self.assertEqual(len(patched), len(stock))
        for offset, _, new_hex in pixer_firmware.PATCHES:
            raw = bytes.fromhex(new_hex)
            self.assertEqual(patched[offset : offset + len(raw)], raw)
        self.assertEqual(typing.get_type_hints(pixer_firmware.main)["return"], int)

    def test_entries_are_the_reviewed_ones(self):
        digest = hashlib.sha256(repr(pixer_firmware.PATCHES).encode()).hexdigest()
        self.assertEqual(digest, PATCHES_SHA256)

    @unittest.skipUnless(STOCK_PATH.is_file(), "stock pixer.bin not present")
    def test_produces_the_reviewed_images(self):
        stock = STOCK_PATH.read_bytes()
        for slot in pixer_firmware.SLOTS:
            with self.subTest(slot=slot):
                patched = pixer_firmware.patch(stock, slot)
                self.assertEqual(hashlib.sha256(patched).hexdigest(), PATCHED_SHA256[slot])
                changed = sum(a != b for a, b in zip(stock, patched))
                self.assertEqual((len(patched), changed), (len(stock), 293))


class RunningSlotTests(unittest.TestCase):
    def test_reads_the_slot_from_a_patched_image_only(self):
        for letter in "TUV":
            self.assertEqual(pixer_firmware.running_slot(f"GBT_170206-1_PX{letter}2"), 2)
            self.assertEqual(pixer_firmware.running_slot(f"GBT_170206-1_PX{letter}3"), 3)
        for other in ("GBT_170206-1_7.8A", "GBT_170206-1_PXT4", "GBT_170206-1_PXW2", ""):
            self.assertIsNone(pixer_firmware.running_slot(other))

    def test_only_images_from_u_refuse_a_short_size(self):
        self.assertTrue(pixer_firmware.refuses_short_size("GBT_170206-1_PXU2"))
        self.assertTrue(pixer_firmware.refuses_short_size("GBT_170206-1_PXV2"))
        for other in ("GBT_170206-1_PXT2", "GBT_170206-1_7.8A", ""):
            self.assertFalse(pixer_firmware.refuses_short_size(other))

    def test_chooses_the_slot_not_running(self):
        self.assertEqual(pixer_firmware.choose_slot("GBT_170206-1_PXT2", None), 3)
        self.assertEqual(pixer_firmware.choose_slot("GBT_170206-1_PXT3", None), 2)
        self.assertEqual(pixer_firmware.choose_slot("GBT_170206-1_7.8A", 2), 2)
        with self.assertRaisesRegex(pixer_firmware.pixer.PixerError, "name the slot"):
            pixer_firmware.choose_slot("GBT_170206-1_7.8A", None)
        with self.assertRaisesRegex(pixer_firmware.pixer.PixerError, "runs slot 3"):
            pixer_firmware.choose_slot("GBT_170206-1_PXT3", 3)


class FakeMcu:
    """Answers like the MCU: one recv() for the path, one for the size."""

    def __init__(self, wait_for_size=False):
        self.wait_for_size = wait_for_size
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.listener.settimeout(5)
        self.port = self.listener.getsockname()[1]
        self.received = {}
        self._closed = False
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self._future = self._pool.submit(self.serve)

    def serve(self):
        try:
            connection, _ = self.listener.accept()
        except OSError:
            if self._closed:
                return
            raise
        with connection:
            connection.settimeout(10)
            assert connection.recv(64) == b"#TEST#"
            connection.sendall(b"Hello PC!")
            assert connection.recv(64) == b"sendFile"
            connection.sendall(b"filepath")
            if self.wait_for_size:  # let the path and the size arrive together
                deadline = time.monotonic() + 5
                while len(connection.recv(128, socket.MSG_PEEK)) <= 64:
                    assert time.monotonic() < deadline, "path and size never both arrived"
                    time.sleep(0.01)
            self.received["path"] = connection.recv(64)
            self.received["size"] = connection.recv(64)
            size = int(self.received["size"])
            connection.sendall(b"Start")
            data = bytearray()
            while len(data) < size:
                chunk = connection.recv(65536)
                if not chunk:
                    break
                data.extend(chunk)
            self.received["data"] = bytes(data)
            connection.sendall(b"OK!")
            self.received["after"] = connection.recv(64)

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.listener.close()
        try:
            self._future.result(timeout=5)
        finally:
            self._pool.shutdown(wait=False)


class InstallTests(unittest.TestCase):
    def test_padded_path_and_size_arriving_together_still_read_apart(self):
        mcu = FakeMcu(wait_for_size=True)
        self.addCleanup(mcu.close)
        image = bytes(range(256)) * 400
        with unittest.mock.patch.object(pixer_firmware, "PATH_GAP", 60):  # never waited for
            pixer_firmware.install(image, "/sys/mcuimg3.bin", "127.0.0.1", mcu.port, pad_path=True)
        mcu.close()
        self.assertEqual(mcu.received["path"], b"/sys/mcuimg3.bin".ljust(64, b"\0"))
        self.assertEqual(mcu.received["size"], str(len(image)).encode())
        self.assertEqual(mcu.received["data"], image)

    def test_sends_path_and_size_in_separate_reads(self):
        mcu = FakeMcu()
        self.addCleanup(mcu.close)
        image = bytes(range(256)) * 400
        with unittest.mock.patch.object(pixer_firmware, "PATH_GAP", 0.2):
            pixer_firmware.install(image, "/sys/mcuimg3.bin", "127.0.0.1", mcu.port)
        mcu.close()
        self.assertEqual(mcu.received["path"], b"/sys/mcuimg3.bin")
        self.assertEqual(mcu.received["size"], str(len(image)).encode())
        self.assertEqual(mcu.received["data"], image)
        self.assertEqual(mcu.received["after"], b"reset")

    def test_write_error_or_missing_confirmation_never_resets_the_frame(self):
        for reply, error in ((b"write error", "Pixer answered 'write error'"),
                             (None, "Pixer did not confirm writing")):
            with self.subTest(reply=reply):
                sock = unittest.mock.MagicMock(spec=socket.socket)
                sock.__enter__.return_value = sock
                replies = [b"Hello PC!", socket.timeout(), b"filepath", socket.timeout(), b"Start", socket.timeout()]
                replies.extend([socket.timeout()] if reply is None else [reply, socket.timeout()])
                sock.recv.side_effect = replies
                with unittest.mock.patch.object(pixer_firmware.pixer, "connect_to_pixer", return_value=sock), \
                        self.assertRaisesRegex(pixer_firmware.pixer.PixerError, error):
                    pixer_firmware.install(b"image", "/sys/mcuimg3.bin", "127.0.0.1", 6000)
                self.assertEqual([call.args[0] for call in sock.sendall.call_args_list],
                                 [b"#TEST#", b"sendFile", b"/sys/mcuimg3.bin", b"5", b"image"])

    def test_install_sets_write_timeout_and_wraps_send_errors(self):
        sock = unittest.mock.MagicMock()
        sock.__enter__.return_value = sock
        timeouts = []
        sock.settimeout.side_effect = timeouts.append
        replies = iter(["Hello PC!", "filepath", "Start"])
        with unittest.mock.patch.object(pixer_firmware.pixer, "connect_to_pixer", return_value=sock), \
                unittest.mock.patch.object(pixer_firmware.pixer, "query", side_effect=lambda *a: next(replies)), \
                unittest.mock.patch.object(pixer_firmware, "PATH_GAP", 0.0):
            sock.sendall.side_effect = [None, socket.timeout("stalled")]
            with self.assertRaisesRegex(pixer_firmware.pixer.PixerError, "timed out sending firmware data"):
                pixer_firmware.install(b"img", "/sys/mcuimg3.bin", "127.0.0.1", 6000)
        self.assertIn(pixer_firmware.WRITE_TIMEOUT, timeouts)


def frame_status(battery=80, mcu="GBT_170206-1_7.8A"):
    return {"Battery": f"{battery}%", "MCU firmware": mcu}


class SlotTests(unittest.TestCase):
    def test_cli_forgets_shown_picture_before_installing(self):
        with tempfile.TemporaryDirectory() as folder:
            shown = Path(folder) / "shown.png"
            shown.write_bytes(b"stale")
            observed = []
            with unittest.mock.patch.object(pixer_firmware.pixer, "SHOWN_PATH", shown), \
                    unittest.mock.patch.object(Path, "read_bytes", return_value=bytes(pixer_firmware.STOCK_SIZE)), \
                    unittest.mock.patch.object(pixer_firmware, "patch", return_value=b"patched"), \
                    unittest.mock.patch.object(pixer_firmware, "check_stock"), \
                    unittest.mock.patch.object(pixer_firmware.pixer, "frame_lock"), \
                    unittest.mock.patch.object(pixer_firmware.pixer, "read_status", return_value=frame_status()), \
                    unittest.mock.patch.object(
                        pixer_firmware, "install", side_effect=lambda *a, **k: observed.append(shown.exists())
                    ), \
                    unittest.mock.patch("sys.stdout", new_callable=io.StringIO), \
                    unittest.mock.patch("sys.stderr"):
                code = pixer_firmware.main(["pixer.bin", "--install", "--slot", "3"])
            self.assertEqual(code, 0)
            self.assertEqual(observed, [False])

    def run_main(self, *args, mcu="GBT_170206-1_7.8A"):
        stock = bytes(pixer_firmware.STOCK_SIZE)
        with tempfile.TemporaryDirectory() as folder, \
                unittest.mock.patch.object(pixer_firmware.pixer, "SHOWN_PATH", Path(folder) / "shown.png"), \
                unittest.mock.patch.object(Path, "read_bytes", return_value=stock), \
                unittest.mock.patch.object(pixer_firmware, "STOCK_SHA256", hashlib.sha256(stock).hexdigest()), \
                unittest.mock.patch.object(pixer_firmware, "patch", side_effect=lambda _, slot: b"patched%d" % slot), \
                unittest.mock.patch.object(pixer_firmware.pixer, "frame_lock"), \
                unittest.mock.patch.object(pixer_firmware.pixer, "read_status", return_value=frame_status(mcu=mcu)), \
                unittest.mock.patch.object(pixer_firmware, "install") as install, \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO) as stdout, \
                unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
            code = pixer_firmware.main(["pixer.bin", *args])
        return code, install, stdout.getvalue() + stderr.getvalue()

    def test_refuses_to_write_without_a_slot_on_an_image_that_does_not_name_one(self):
        for action in ("--install", "--restore"):
            code, install, out = self.run_main(action)
            self.assertEqual(code, 1)
            self.assertIn("name the slot", out)
            install.assert_not_called()

    def test_writes_the_slot_the_frame_is_not_running(self):
        for running, other in (("2", "3"), ("3", "2")):
            for letter, padded in (("T", False), ("U", True)):
                code, install, out = self.run_main("--install", mcu=f"GBT_170206-1_PX{letter}{running}")
                self.assertEqual(code, 0)
                self.assertEqual(install.call_args.args[:2], (b"patched" + other.encode(), f"/sys/mcuimg{other}.bin"))
                self.assertEqual(install.call_args.kwargs, {"pad_path": padded})
                self.assertIn(f"GBT_170206-1_PXV{other}", out)

    def test_refuses_the_slot_the_frame_reports_running(self):
        code, install, out = self.run_main("--install", "--slot", "3", mcu="GBT_170206-1_PXT3")
        self.assertEqual(code, 1)
        self.assertIn("runs slot 3", out)
        install.assert_not_called()

    def test_output_needs_a_slot(self):
        code, install, out = self.run_main("--output", "patched.bin")
        self.assertEqual(code, 1)
        self.assertIn("--output needs --slot", out)

    def test_install_and_restore_conflict_before_reading_the_stock_file(self):
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, unittest.mock.patch("sys.stderr", err):
            stock = Path(folder) / "missing.bin"
            code = pixer_firmware.main([str(stock), "--install", "--restore", "--slot", "3"])
        self.assertEqual(code, 1)
        self.assertIn("choose --install or --restore", err.getvalue())

    def test_low_battery_keeps_the_current_picture_and_does_not_install(self):
        battery = pixer_firmware.MIN_BATTERY - 1
        with tempfile.TemporaryDirectory() as folder:
            stock, shown = Path(folder) / "stock.bin", Path(folder) / "shown.png"
            stock.write_bytes(b"stock")
            shown.write_bytes(b"last picture")
            err = io.StringIO()
            with unittest.mock.patch.object(pixer_firmware.pixer, "SHOWN_PATH", shown), \
                    unittest.mock.patch.object(pixer_firmware.pixer, "LOCK_DIR", Path(folder)), \
                    unittest.mock.patch.object(pixer_firmware, "patch", return_value=b"patched"), \
                    unittest.mock.patch.object(pixer_firmware, "check_stock"), \
                    unittest.mock.patch.object(pixer_firmware.pixer, "read_status", return_value=frame_status(battery)), \
                    unittest.mock.patch.object(pixer_firmware, "install") as install, \
                    unittest.mock.patch("sys.stderr", err):
                code = pixer_firmware.main([str(stock), "--install", "--slot", "3", "--host", "127.0.0.1"])
            self.assertEqual(code, 1)
            self.assertIn(f"battery is {battery}%", err.getvalue())
            self.assertEqual(shown.read_bytes(), b"last picture")
            install.assert_not_called()

    def test_invalid_host_exits_with_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            stock = Path(folder) / "stock.bin"
            stock.write_bytes(b"stock")
            err = io.StringIO()
            with unittest.mock.patch.object(pixer_firmware, "patch", return_value=b"patched"), \
 unittest.mock.patch.object(pixer_firmware, "check_stock"), \
                    unittest.mock.patch("sys.stderr", err):
                code = pixer_firmware.main([str(stock), "--install", "--slot", "3", "--host", "invalid/host"])
        self.assertEqual(code, 1)
        self.assertIn("invalid host for frame lock", err.getvalue())

    def test_writes_the_named_slot(self):
        stock = bytes(pixer_firmware.STOCK_SIZE)
        code, install, out = self.run_main("--install", "--slot", "2")
        self.assertEqual(code, 0)
        self.assertEqual(install.call_args.args[:2], (b"patched2", "/sys/mcuimg2.bin"))
        self.assertIn("will report GBT_170206-1_PXV2", out)
        code, install, out = self.run_main("--restore", "--slot", "3")
        self.assertEqual(code, 0)
        self.assertEqual(install.call_args.args[:2], (stock, "/sys/mcuimg3.bin"))
        self.assertIn("Next time, use --slot 2", out)


if __name__ == "__main__":
    unittest.main()
