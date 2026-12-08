import hashlib
import io
import importlib.util
import socket
import sys
import tempfile
import threading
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
# sha256 of the patched image whose disassembly was reviewed.
PATCHED_SHA256 = "e71f4316faa29ccbec0996c6eb6b18e50de558ef70a312c3111949a8b58bd08d"


class PatchTests(unittest.TestCase):
    def test_refuses_an_image_that_is_not_stock(self):
        with self.assertRaises(pixer_firmware.pixer.PixerError):
            pixer_firmware.patch(bytes(pixer_firmware.STOCK_SIZE))

    def test_patches_every_entry_on_a_synthetic_stock_image(self):
        synthetic = bytearray(pixer_firmware.STOCK_SIZE)
        for offset, stock_hex, _ in pixer_firmware.PATCHES:
            raw = bytes.fromhex(stock_hex)
            synthetic[offset : offset + len(raw)] = raw
        stock = bytes(synthetic)
        digest = hashlib.sha256(stock).hexdigest()
        with unittest.mock.patch.object(pixer_firmware, "STOCK_SHA256", digest):
            patched = pixer_firmware.patch(stock)
        self.assertEqual(len(patched), len(stock))
        for offset, _, new_hex in pixer_firmware.PATCHES:
            raw = bytes.fromhex(new_hex)
            self.assertEqual(patched[offset : offset + len(raw)], raw)
        self.assertEqual(typing.get_type_hints(pixer_firmware.main)["return"], int)

    @unittest.skipUnless(STOCK_PATH.is_file(), "stock pixer.bin not present")
    def test_produces_the_reviewed_image(self):
        stock = STOCK_PATH.read_bytes()
        patched = pixer_firmware.patch(stock)
        self.assertEqual(hashlib.sha256(patched).hexdigest(), PATCHED_SHA256)
        changed = sum(a != b for a, b in zip(stock, patched))
        self.assertEqual((len(patched), changed), (len(stock), 139))


class FakeMcu:
    """Answers like the MCU: one recv() for the path, one for the size."""

    def __init__(self):
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.listener.settimeout(5)
        self.port = self.listener.getsockname()[1]
        self.received = {}
        self.error = None
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        try:
            connection, _ = self.listener.accept()
            with connection:
                connection.settimeout(10)
                assert connection.recv(64) == b"#TEST#"
                connection.sendall(b"Hello PC!")
                assert connection.recv(64) == b"sendFile"
                connection.sendall(b"filepath")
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
        except OSError as exc:
            if self.listener.fileno() != -1:
                self.error = exc
        except Exception as exc:  # noqa: BLE001
            self.error = exc

    def close(self):
        self.listener.close()
        self.thread.join(5)
        if self.error is not None:
            err, self.error = self.error, None
            raise err


class InstallTests(unittest.TestCase):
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
class SlotTests(unittest.TestCase):
    def test_cli_forgets_shown_picture_before_installing(self):
        with tempfile.TemporaryDirectory() as folder:
            shown = Path(folder) / "shown.png"
            shown.write_bytes(b"stale")
            observed = []
            with unittest.mock.patch.object(pixer_firmware.pixer, "SHOWN_PATH", shown), \
                    unittest.mock.patch.object(Path, "read_bytes", return_value=bytes(pixer_firmware.STOCK_SIZE)), \
                    unittest.mock.patch.object(pixer_firmware, "patch", return_value=b"patched"), \
                    unittest.mock.patch.object(pixer_firmware.pixer, "frame_lock"), \
                    unittest.mock.patch.object(pixer_firmware.pixer, "read_battery", return_value=80), \
                    unittest.mock.patch.object(
                        pixer_firmware, "install", side_effect=lambda *a: observed.append(shown.exists())
                    ), \
                    unittest.mock.patch("sys.stdout", new_callable=io.StringIO), \
                    unittest.mock.patch("sys.stderr"):
                code = pixer_firmware.main(["pixer.bin", "--install", "--slot", "3"])
            self.assertEqual(code, 0)
            self.assertEqual(observed, [False])

    def run_main(self, *args):
        stock = bytes(pixer_firmware.STOCK_SIZE)
        with unittest.mock.patch.object(Path, "read_bytes", return_value=stock), \
                unittest.mock.patch.object(pixer_firmware, "patch", return_value=b"patched"), \
                unittest.mock.patch.object(pixer_firmware.pixer, "frame_lock"), \
                unittest.mock.patch.object(pixer_firmware.pixer, "read_battery", return_value=80), \
                unittest.mock.patch.object(pixer_firmware, "install") as install, \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO) as stdout, \
                unittest.mock.patch("sys.stderr"):
            code = pixer_firmware.main(["pixer.bin", *args])
        return code, install, stdout.getvalue()

    def test_refuses_to_write_without_a_slot(self):
        for action in ("--install", "--restore"):
            code, install, _ = self.run_main(action)
            self.assertEqual(code, 1)
            install.assert_not_called()

    def test_writes_the_named_slot(self):
        stock = bytes(pixer_firmware.STOCK_SIZE)
        for action, slot, image, other in (("--install", "2", b"patched", "3"), ("--restore", "3", stock, "2")):
            code, install, out = self.run_main(action, "--slot", slot)
            self.assertEqual(code, 0)
            self.assertEqual(install.call_args.args[:2], (image, f"/sys/mcuimg{slot}.bin"))
            self.assertIn(f"Next time, use --slot {other}", out)
            self.assertEqual("Pixer! app" in out, other == "2")


if __name__ == "__main__":
    unittest.main()
