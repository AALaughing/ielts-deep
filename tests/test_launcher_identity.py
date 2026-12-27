"""Tests for A03 launcher project/data identity and safe instance reuse."""
from __future__ import annotations

import hashlib
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import ProxyHandler, build_opener

import app as app_mod
import db
import run
from core.launcher import PROJECT_ROOT, path_id, probe_health, resolve_data_dir


def _free_even_port_pair() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LauncherIdentityTests(unittest.TestCase):
    def test_path_ids_and_data_dir_resolution(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            same_a = base / "dir1" / "data"
            same_b = base / "dir2" / "data"
            same_a.mkdir(parents=True)
            same_b.mkdir(parents=True)
            self.assertNotEqual(path_id(same_a), path_id(same_b))

            equiv = base / "dir1" / "." / "data"
            self.assertEqual(path_id(same_a), path_id(equiv))
            if os.name == "nt":
                upper_variant = Path(str(same_a).upper())
                self.assertEqual(path_id(same_a), path_id(upper_variant))

            # Explicit unwritable --data-dir (file in place of dir) must fail, NOT fall back
            blocker = base / "not-a-dir"
            blocker.write_text("file", encoding="utf-8")
            with self.assertRaises(OSError):
                resolve_data_dir(str(blocker), lambda: base / "unused-default")

    def test_live_dual_dirs_with_spaces_and_chinese_and_reuse_rules(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            dir_a = base / "目录 A 空格" / "data"
            dir_b = base / "目录 B 空格" / "data"
            app_a = app_mod.create_app(data_dir=dir_a, seed_demo=False)
            app_b = app_mod.create_app(data_dir=dir_b, seed_demo=False)

            conn_a = db.connect(app_a.config["DB_PATH"])
            conn_b = db.connect(app_b.config["DB_PATH"])
            try:
                with db.write_tx(conn_a):
                    conn_a.execute("INSERT INTO papers(id,title,exam_type) VALUES('mark-A','Marker A','academic')")
                with db.write_tx(conn_b):
                    conn_b.execute("INSERT INTO papers(id,title,exam_type) VALUES('mark-B','Marker B','academic')")
            finally:
                conn_a.close()
                conn_b.close()

            port_a = _free_even_port_pair()
            srv_a, bound_a = run.create_available_server(
                app_a,
                "127.0.0.1",
                port_a,
                expected_project_id=path_id(PROJECT_ROOT),
                expected_data_id=path_id(dir_a),
            )
            self.assertIsNotNone(srv_a)
            t_a = threading.Thread(target=srv_a.run, daemon=True)
            t_a.start()
            srv_b = None
            try:
                # Starting B at the same candidate base port must skip A and bind another port
                srv_b, bound_b = run.create_available_server(
                    app_b,
                    "127.0.0.1",
                    bound_a,
                    expected_project_id=path_id(PROJECT_ROOT),
                    expected_data_id=path_id(dir_b),
                )
                self.assertIsNotNone(srv_b)
                self.assertNotEqual(bound_a, bound_b)
                t_b = threading.Thread(target=srv_b.run, daemon=True)
                t_b.start()

                opener = build_opener(ProxyHandler({}))
                ha = json.load(opener.open(f"http://127.0.0.1:{bound_a}/api/health", timeout=2))["data"]
                hb = json.load(opener.open(f"http://127.0.0.1:{bound_b}/api/health", timeout=2))["data"]
                self.assertEqual(ha["dataId"], path_id(dir_a))
                self.assertEqual(hb["dataId"], path_id(dir_b))
                self.assertEqual(ha["projectId"], hb["projectId"])
                self.assertNotEqual(ha["dataId"], hb["dataId"])
                self.assertNotIn("目录", json.dumps(ha, ensure_ascii=False))

                # Starting same dir A with equivalent relative path reuses bound_a
                equiv_a = dir_a / "."
                srv_a2, reused_port = run.create_available_server(
                    app_a,
                    "127.0.0.1",
                    bound_a,
                    expected_project_id=path_id(PROJECT_ROOT),
                    expected_data_id=path_id(equiv_a),
                )
                self.assertIsNone(srv_a2)
                self.assertEqual(reused_port, bound_a)

                # find_healthy_instance finds exact match and never confuses B for A
                with patch.object(run, "port_candidates", side_effect=lambda p: [bound_a, bound_b]):
                    found_b = run.find_healthy_instance(
                        "127.0.0.1",
                        bound_a,
                        expected_project_id=path_id(PROJECT_ROOT),
                        expected_data_id=path_id(dir_b),
                    )
                    self.assertEqual(found_b, bound_b)
            finally:
                try:
                    srv_a.close()
                except Exception:
                    pass
                if srv_b is not None:
                    try:
                        srv_b.close()
                    except Exception:
                        pass

    def test_incompatible_legacy_instance_blocks_reuse_and_no_browser_flags(self):
        legacy_payload = json.dumps({"ok": True, "data": {"version": "1.5.2", "instanceId": "old1", "status": "ok"}}).encode("utf-8")

        class LegacyHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(legacy_payload)

            def log_message(self, *args):
                pass

        srv = HTTPServer(("127.0.0.1", 0), LegacyHandler)
        port = srv.server_port
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            status, _ = probe_health(
                "127.0.0.1",
                port,
                expected_version=db.APP_VERSION,
                expected_project_id=path_id(PROJECT_ROOT),
                expected_data_id="any",
            )
            self.assertEqual(status, "legacy_ielts")

            with tempfile.TemporaryDirectory() as td:
                dir_x = Path(td) / "x"
                # --init-only does not open browser or inspect running instance
                with (
                    patch.object(sys, "argv", ["run.py", "--data-dir", str(dir_x), "--init-only", "--port", str(port)]),
                    patch.object(run, "open_browser") as ob,
                ):
                    rc = run.main()
                    self.assertEqual(rc, 0)
                    ob.assert_not_called()

                # Running normal main against legacy IELTS port refuses to start dual writer
                with (
                    patch.object(sys, "argv", ["run.py", "--data-dir", str(dir_x), "--no-browser", "--port", str(port)]),
                    patch.object(run, "inspect_candidate_ports", return_value=("legacy_ielts", port, {"version": "1.5.2"})),
                    patch.object(run, "open_browser") as ob2,
                ):
                    rc2 = run.main()
                    self.assertEqual(rc2, 1)
                    ob2.assert_not_called()
        finally:
            srv.shutdown()
            srv.server_close()

    def test_write_probe_preserves_existing_sentinel_files(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "中文 空格目录"
            target.mkdir(parents=True)
            sentinel_old = target / ".write-test"
            sentinel_prefix = target / ".ielts-probe-keep"
            sentinel_old.write_bytes(b"user-important-file-1")
            sentinel_prefix.write_bytes(b"user-important-file-2")
            sha_old = hashlib.sha256(sentinel_old.read_bytes()).hexdigest()
            sha_prefix = hashlib.sha256(sentinel_prefix.read_bytes()).hexdigest()

            resolved, note = resolve_data_dir(str(target), lambda: Path(td) / "unused")
            self.assertEqual(resolved, target.resolve())
            self.assertIsNone(note)
            # Re-run to check repeated startup
            resolve_data_dir(str(target), lambda: Path(td) / "unused")

            self.assertTrue(sentinel_old.is_file())
            self.assertTrue(sentinel_prefix.is_file())
            self.assertEqual(hashlib.sha256(sentinel_old.read_bytes()).hexdigest(), sha_old)
            self.assertEqual(hashlib.sha256(sentinel_prefix.read_bytes()).hexdigest(), sha_prefix)
            self.assertEqual(sorted(p.name for p in target.iterdir()), [".ielts-probe-keep", ".write-test"])


if __name__ == "__main__":
    unittest.main()
