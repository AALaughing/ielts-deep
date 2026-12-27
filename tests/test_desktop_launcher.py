"""Windows smoke test for the desktop shortcut, using only disposable data."""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.request import ProxyHandler, build_opener

from core.launcher import PROJECT_ROOT, path_id


@unittest.skipUnless(os.name == "nt", "Windows desktop launch")
class DesktopLauncherTests(unittest.TestCase):
    def test_windowless_reuse_and_scoped_stop(self):
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        self.assertTrue(pythonw.is_file())
        # A GUI-subsystem interpreter launches without a terminal even from Explorer.
        with pythonw.open("rb") as binary:
            binary.seek(0x3C)
            pe_offset = int.from_bytes(binary.read(4), "little")
            binary.seek(pe_offset + 24 + 68)
            self.assertEqual(int.from_bytes(binary.read(2), "little"), 2)
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "模拟 练习"
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            command = [
                str(pythonw), "-B", str(PROJECT_ROOT / "windows" / "desktop.pyw"),
                "--port", str(port), "--no-browser", "--data-dir", str(data),
            ]
            opener = build_opener(ProxyHandler({}))
            url = f"http://127.0.0.1:{port}/api/health"

            def health():
                with opener.open(url, timeout=2) as response:
                    return json.load(response)["data"]

            def invoke(*args):
                subprocess.run([*command, *args], check=True, timeout=15)

            process = subprocess.Popen(command)
            try:
                deadline = time.monotonic() + 30
                while True:
                    self.assertIsNone(process.poll(), "desktop.pyw exited during startup")
                    try:
                        info = health()
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            self.fail("No response from the isolated background server")
                        time.sleep(0.15)
                self.assertEqual(info["projectId"], path_id(PROJECT_ROOT))
                self.assertEqual(info["dataId"], path_id(data))
                invoke()
                self.assertEqual(health()["instanceId"], info["instanceId"])
                # A different directory must never stop our server.
                invoke("--stop", "--data-dir", str(Path(tmp) / "other"))
                self.assertEqual(health()["instanceId"], info["instanceId"])
                invoke("--stop")
                self.assertEqual(process.wait(timeout=12), 0)
                with self.assertRaises(OSError):
                    health()
                log = (data / "logs" / "app.log").read_text(encoding="utf-8")
                self.assertIn("正在后台运行", log)
                self.assertIn("后台服务已停止", log)
                invoke("--stop")
            finally:
                if process.poll() is None:
                    # Only the child created by this test can be cleaned up here.
                    process.terminate()
                    process.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
