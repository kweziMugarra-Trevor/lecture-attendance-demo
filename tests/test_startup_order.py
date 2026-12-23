import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app.py"
ADMIN_URL_RE = re.compile(r"http://127\.0\.0\.1:(\d+)/admin/([A-Za-z0-9_-]+)")


class StartupOrderTests(unittest.TestCase):
    def test_missing_source_bundle_fails_fast(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            isolated_app = Path(temp_dir) / "app.py"
            shutil.copy2(APP, isolated_app)
            result = subprocess.run(
                [sys.executable, str(isolated_app)],
                cwd=temp_dir,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("source bundle is missing", result.stderr.lower())
        self.assertNotIn("/admin/", result.stdout + result.stderr)

    def test_missing_create_class_route_aborts_before_admin_link_or_server(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            isolated_root = Path(temp_dir)
            isolated_app = isolated_root / "app.py"
            isolated_source = isolated_root / "server_source"
            isolated_source.mkdir()
            shutil.copy2(APP, isolated_app)
            for part_number in range(1, 11):
                shutil.copy2(
                    ROOT / "server_source" / f"part{part_number}.txt",
                    isolated_source / f"part{part_number}.txt",
                )

            env = os.environ.copy()
            for name in (
                "ATTENDANCE_DB",
                "ATTENDANCE_PORT",
                "ATTENDANCE_HOST",
                "ATTENDANCE_PUBLIC_URL",
                "ATTENDANCE_BIND_HOST",
            ):
                env.pop(name, None)
            env.update(
                ATTENDANCE_DB=str(isolated_root / "synthetic-attendance.sqlite3"),
                ATTENDANCE_PORT="0",
                ATTENDANCE_BIND_HOST="127.0.0.1",
            )
            result = subprocess.run(
                [sys.executable, str(isolated_app)],
                cwd=isolated_root,
                env=env,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("required admin route create_class", result.stderr)
        self.assertNotIn("/admin/", result.stdout + result.stderr)

    def test_real_script_serves_admin_after_all_routes_are_registered(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]

        with tempfile.TemporaryDirectory() as temp_dir:
            env = os.environ.copy()
            for name in (
                "ATTENDANCE_DB",
                "ATTENDANCE_PORT",
                "ATTENDANCE_HOST",
                "ATTENDANCE_PUBLIC_URL",
                "ATTENDANCE_BIND_HOST",
            ):
                env.pop(name, None)
            env.update(
                ATTENDANCE_DB=str(Path(temp_dir) / "synthetic-attendance.sqlite3"),
                ATTENDANCE_PORT=str(port),
                ATTENDANCE_BIND_HOST="127.0.0.1",
            )

            process = subprocess.Popen(
                [sys.executable, str(APP)],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            lines = queue.Queue()

            def collect_output():
                for line in process.stdout:
                    lines.put(line)

            reader = threading.Thread(target=collect_output, daemon=True)
            reader.start()
            startup_text = ""
            match = None
            deadline = time.monotonic() + 10
            try:
                while time.monotonic() < deadline and process.poll() is None:
                    try:
                        startup_text += lines.get(timeout=0.1)
                    except queue.Empty:
                        continue
                    match = ADMIN_URL_RE.search(startup_text)
                    if match:
                        break

                self.assertIsNotNone(
                    match,
                    "server did not print its expected localhost admin URL",
                )
                self.assertEqual(int(match.group(1)), port)
                admin_url = f"http://127.0.0.1:{port}/admin/{match.group(2)}"

                response = None
                last_error = None
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    try:
                        response = urllib.request.urlopen(admin_url, timeout=0.5)
                        break
                    except urllib.error.HTTPError as exc:
                        self.fail(f"admin GET returned HTTP {exc.code}")
                    except (urllib.error.URLError, TimeoutError, OSError) as exc:
                        last_error = exc
                        time.sleep(0.05)

                self.assertIsNotNone(response, "localhost admin server did not become ready")
                with response:
                    self.assertEqual(response.status, 200)
                    page = response.read()
                self.assertIn(b"classes/create", page)
                self.assertTrue(process.poll() is None, "server exited after its admin GET")
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                if process.stdout:
                    process.stdout.close()


if __name__ == "__main__":
    unittest.main()
