"""End-to-end tests for the local HTTP transfer protocol.

These use two real AirShare instances, two temporary download folders and real
HTTP requests. No browser, cloud service or external dependency is involved.
"""

from __future__ import annotations

import http.client
import io
import json
import shutil
import socket
import tempfile
import zipfile
import time
import unittest
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from airshare.config import Preferences
from airshare.core import AirShareCore
from airshare.util import best_lan_ip


def free_udp_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def http_json(
    port: int,
    method: str,
    path: str,
    payload: Optional[Dict[str, Any]] = None,
    *,
    raw: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    host: str = "127.0.0.1",
    cookie: str = "",
) -> Tuple[int, Dict[str, Any], Dict[str, str]]:
    conn = http.client.HTTPConnection(host, port, timeout=10)
    body = None
    request_headers = {"Accept": "application/json"}
    if headers:
        request_headers.update(headers)
    if method not in {"GET", "HEAD"}:
        request_headers.setdefault("X-AirShare-Request", "1")
    if cookie:
        request_headers["Cookie"] = cookie
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    elif raw is not None:
        body = raw
        request_headers["Content-Type"] = "application/octet-stream"
    try:
        conn.request(method, path, body=body, headers=request_headers)
        response = conn.getresponse()
        data = response.read(4 * 1024 * 1024)
        parsed: Dict[str, Any] = {}
        if data:
            try:
                maybe = json.loads(data.decode("utf-8"))
                if isinstance(maybe, dict):
                    parsed = maybe
            except (ValueError, UnicodeError):
                parsed = {"_raw": data}
        response_headers = {key.lower(): value for key, value in response.getheaders()}
        return response.status, parsed, response_headers
    finally:
        conn.close()


class AirShareIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.mkdtemp(prefix="airshare-test-"))
        self.cores = []
        self.a = self.make_core("A", "Alice 的 Mac")
        self.b = self.make_core("B", "Bob 的 Windows")
        self.a.start()
        self.b.start()
        self.peer = self.a.add_manual_peer(f"127.0.0.1:{self.b.http_port}")
        self.assertEqual(self.peer["id"], self.b.device_id)

    def make_core(self, name: str, display_name: str) -> AirShareCore:
        home = self.temp / f"{name}-home"
        downloads = self.temp / f"{name}-downloads"
        prefs = Preferences(home, downloads)
        prefs.name = display_name
        core = AirShareCore(
            preferences=prefs,
            download_dir=downloads,
            discovery_port=free_udp_port(),
            http_port=0,
            auto_open_browser=False,
        )
        self.cores.append(core)
        return core

    def tearDown(self):
        for core in reversed(self.cores):
            try:
                core.stop()
            except Exception:
                pass
        shutil.rmtree(self.temp, ignore_errors=True)

    def wait_for(self, predicate, timeout: float = 8.0, interval: float = 0.1):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            last = predicate()
            if last:
                return last
            time.sleep(interval)
        self.fail(f"condition was not met within {timeout}s (last={last!r})")

    def state(self, core: AirShareCore) -> Dict[str, Any]:
        status, body, _ = http_json(core.http_port, "GET", "/api/state")
        self.assertEqual(status, 200, body)
        return body

    def create_offer(self, files, message="") -> Dict[str, Any]:
        status, body, _ = http_json(
            self.a.http_port,
            "POST",
            "/api/outbox",
            {"peer_id": self.peer["id"], "message": message, "files": files},
        )
        self.assertEqual(status, 201, body)
        return body

    def pending_on_b(self, outgoing_id: str) -> Dict[str, Any]:
        def find():
            state = self.state(self.b)
            pending = [item for item in state["incoming"] if item["status"] == "pending"]
            return pending[-1] if pending else None

        item = self.wait_for(find)
        self.assertEqual(item["direction"], "in")
        return item

    def outgoing_on_a(self, outgoing_id: str, status: str) -> Dict[str, Any]:
        def find():
            for item in self.state(self.a)["outgoing"]:
                if item["id"] == outgoing_id and item["status"] == status:
                    return item
            return None

        return self.wait_for(find)

    def accept_on_b(self, incoming_id: str) -> Dict[str, Any]:
        status, body, _ = http_json(
            self.b.http_port, "POST", f"/api/incoming/{incoming_id}/accept"
        )
        self.assertEqual(status, 200, body)
        return body

    def test_file_round_trip(self):
        content = b"hello airshare\n" * 4096
        transfer = self.create_offer(
            [{"name": "report.txt", "relative_path": "项目资料/report.txt", "size": len(content)}],
            message="请查收",
        )
        incoming = self.pending_on_b(transfer["id"])
        self.assertEqual(incoming["peer_name"], "Alice 的 Mac")
        self.assertEqual(incoming["total_size"], len(content))
        # An upload without the one-time capability token must not be accepted.
        status, _, _ = http_json(
            self.b.http_port,
            "PUT",
            f"/api/peer/offers/{incoming['id']}/files/0",
            raw=content,
            headers={"Authorization": "Bearer wrong-token"},
        )
        self.assertIn(status, (403, 409))

        accepted = self.accept_on_b(incoming["id"])
        self.assertEqual(accepted["status"], "accepted")
        self.outgoing_on_a(transfer["id"], "accepted")

        status, body, _ = http_json(
            self.a.http_port,
            "PUT",
            f"/api/outbox/{transfer['id']}/files/0",
            raw=content,
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(body["transfer"]["status"], "completed")

        state_b = self.state(self.b)
        done = [item for item in state_b["incoming"] if item["id"] == incoming["id"]][0]
        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["progress"], 100)
        saved = self.b.download_dir / "项目资料" / "report.txt"
        self.assertTrue(saved.is_file())
        self.assertEqual(saved.read_bytes(), content)

        state_a = self.state(self.a)
        completed = [item for item in state_a["outgoing"] if item["id"] == transfer["id"]][0]
        self.assertEqual(completed["status"], "completed")
        history = [item for item in state_a["history"] if item["id"] == transfer["id"]][0]
        self.assertEqual(history["status"], "completed")

    def test_duplicate_received_names_are_renamed_without_extra_folder(self):
        def receive(name: str, content: bytes) -> None:
            transfer = self.create_offer(
                [{"name": name, "relative_path": name, "size": len(content)}]
            )
            incoming = self.pending_on_b(transfer["id"])
            self.accept_on_b(incoming["id"])
            self.outgoing_on_a(transfer["id"], "accepted")
            status, body, _ = http_json(
                self.a.http_port,
                "PUT",
                f"/api/outbox/{transfer['id']}/files/0",
                raw=content,
            )
            self.assertEqual(status, 200, body)
            done = [
                item
                for item in self.state(self.b)["incoming"]
                if item["id"] == incoming["id"]
            ][0]
            self.assertEqual(done["status"], "completed")
            return str(done["files"][0].get("name", ""))

        first = b"first duplicate\n"
        second = b"second duplicate\n"
        receive("重复文件.txt", first)
        receive("重复文件.txt", second)
        self.assertEqual((self.b.download_dir / "重复文件.txt").read_bytes(), first)
        self.assertEqual((self.b.download_dir / "重复文件 (1).txt").read_bytes(), second)
        # No dated per-transfer folder is created.
        self.assertEqual([path.name for path in self.b.download_dir.iterdir() if path.is_dir()], [])

    def test_hidden_rejects_incoming_but_still_allows_outgoing(self):
        status, body, _ = http_json(
            self.b.http_port, "POST", "/api/visibility", {"hidden": True}
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(body["hidden"])
        self.assertTrue(self.state(self.b)["device"]["hidden"])

        offer = {
            "sender": {
                "id": self.a.device_id,
                "name": "Alice 的 Mac",
                "platform": "macOS",
            },
            "files": [{"name": "secret.txt", "relative_path": "secret.txt", "size": 1}],
        }
        status, body, _ = http_json(self.b.http_port, "POST", "/api/peer/offers", offer)
        self.assertEqual(status, 403, body)
        self.assertIn("隐身", str(body.get("error", "")))
        self.assertFalse(
            [item for item in self.state(self.b)["incoming"] if item["status"] == "pending"]
        )

        # B is hidden from discovery, but an explicitly known peer can still
        # receive B's outgoing offer. Being hidden only blocks incoming.
        peer_a = self.b.add_manual_peer(f"127.0.0.1:{self.a.http_port}")
        status, body, _ = http_json(
            self.b.http_port,
            "POST",
            "/api/outbox",
            {
                "peer_id": peer_a["id"],
                "files": [{"name": "hello.txt", "relative_path": "hello.txt", "size": 5}],
            },
        )
        self.assertEqual(status, 201, body)

        def find_pending():
            for item in self.state(self.a)["incoming"]:
                if item["status"] == "pending" and item["peer_name"] == "Bob 的 Windows":
                    return item
            return None

        self.assertIsNotNone(self.wait_for(find_pending))

    def test_decline_is_reported_to_sender(self):
        transfer = self.create_offer(
            [{"name": "nope.txt", "relative_path": "nope.txt", "size": 1}]
        )
        incoming = self.pending_on_b(transfer["id"])
        status, body, _ = http_json(
            self.b.http_port, "POST", f"/api/incoming/{incoming['id']}/decline"
        )
        self.assertEqual(status, 200, body)
        finished = self.outgoing_on_a(transfer["id"], "declined")
        self.assertEqual(finished["status"], "declined")

    def test_offer_cannot_be_uploaded_before_acceptance(self):
        transfer = self.create_offer(
            [{"name": "early.txt", "relative_path": "early.txt", "size": 3}]
        )
        self.pending_on_b(transfer["id"])
        status, _, _ = http_json(
            self.a.http_port,
            "PUT",
            f"/api/outbox/{transfer['id']}/files/0",
            raw=b"abc",
        )
        self.assertEqual(status, 409)

    def test_relative_paths_cannot_escape_download_folder(self):
        content = b"escaped?"
        transfer = self.create_offer(
            [{"name": "escape.txt", "relative_path": "../../escape.txt", "size": len(content)}]
        )
        incoming = self.pending_on_b(transfer["id"])
        self.assertNotIn("..", incoming["files"][0]["relative_path"])
        self.accept_on_b(incoming["id"])
        self.outgoing_on_a(transfer["id"], "accepted")
        status, body, _ = http_json(
            self.a.http_port,
            "PUT",
            f"/api/outbox/{transfer['id']}/files/0",
            raw=content,
        )
        self.assertEqual(status, 200, body)
        saved = self.b.download_dir / "escape.txt"
        self.assertTrue(saved.is_file())
        self.assertFalse((self.temp / "escape.txt").exists())


    def test_zip_download_for_completed_transfer(self):
        contents = [b"first file\n", b"second file data\n"]
        transfer = self.create_offer(
            [
                {"name": "one.txt", "relative_path": "docs/one.txt", "size": len(contents[0])},
                {"name": "two.txt", "relative_path": "two.txt", "size": len(contents[1])},
            ]
        )
        incoming = self.pending_on_b(transfer["id"])
        self.accept_on_b(incoming["id"])
        self.outgoing_on_a(transfer["id"], "accepted")
        for index, content in enumerate(contents):
            status, body, _ = http_json(
                self.a.http_port,
                "PUT",
                f"/api/outbox/{transfer['id']}/files/{index}",
                raw=content,
            )
            self.assertEqual(status, 200, body)

        conn = http.client.HTTPConnection("127.0.0.1", self.b.http_port, timeout=10)
        try:
            conn.request("GET", f"/api/incoming/{incoming['id']}/download.zip")
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.getheader("Content-Type"), "application/zip")
            payload = response.read()
        finally:
            conn.close()
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            names = archive.namelist()
            self.assertEqual(len(names), 2)
            self.assertTrue(any(name.endswith("/docs/one.txt") for name in names))
            self.assertTrue(any(name.endswith("/two.txt") for name in names))
            first = next(name for name in names if name.endswith("/docs/one.txt"))
            self.assertEqual(archive.read(first), contents[0])

    def test_admin_mutations_require_client_marker(self):
        status, body, _ = http_json(
            self.a.http_port,
            "POST",
            "/api/peers/refresh",
            headers={"X-AirShare-Request": ""},
        )
        self.assertEqual(status, 403, body)

    def test_untrusted_host_header_is_rejected(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.a.http_port, timeout=5)
        try:
            conn.request("GET", "/api/public/info", headers={"Host": "evil.example"})
            response = conn.getresponse()
            self.assertEqual(response.status, 421)
            response.read()
        finally:
            conn.close()

    def test_large_manifest_is_rejected(self):
        files = [
            {"name": f"f{i}.txt", "relative_path": f"f{i}.txt", "size": 1}
            for i in range(501)
        ]
        status, _, _ = http_json(
            self.a.http_port,
            "POST",
            "/api/outbox",
            {"peer_id": self.peer["id"], "files": files},
        )
        self.assertEqual(status, 400)

    @unittest.skipUnless(best_lan_ip(), "No LAN address available")
    def test_remote_browser_requires_access_code(self):
        lan = best_lan_ip()
        assert lan
        try:
            status, body, _ = http_json(self.a.http_port, "GET", "/api/session", host=lan)
        except OSError as exc:
            self.skipTest(f"LAN interface not reachable from test client: {exc}")
        # If macOS routes the connection via loopback, this host cannot exercise
        # the remote branch. Most real LAN configurations do not.
        if body.get("local"):
            self.skipTest("The host network stack looped back to localhost")
        self.assertFalse(body["authenticated"])
        status, _, _ = http_json(self.a.http_port, "GET", "/api/state", host=lan)
        self.assertEqual(status, 401)
        status, _, headers = http_json(
            self.a.http_port,
            "POST",
            "/api/session/unlock",
            {"code": self.a.access_code},
            host=lan,
        )
        self.assertEqual(status, 200)
        cookie_header = headers.get("set-cookie", "")
        self.assertIn("airshare_session=", cookie_header)
        cookie = cookie_header.split(";", 1)[0]
        status, state, _ = http_json(
            self.a.http_port, "GET", "/api/state", host=lan, cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertFalse(state["local"])
        self.assertIsNone(state["device"]["access_code"])
        self.assertEqual(state["device"]["lan_urls"], [])
        status, _, _ = http_json(
            self.a.http_port,
            "POST",
            "/api/transfers/anything/reveal",
            host=lan,
            cookie=cookie,
        )
        self.assertEqual(status, 403)

    def test_history_survives_core_restart(self):
        # Finish a tiny transfer first.
        content = b"x"
        transfer = self.create_offer(
            [{"name": "persist.txt", "relative_path": "persist.txt", "size": len(content)}]
        )
        incoming = self.pending_on_b(transfer["id"])
        self.accept_on_b(incoming["id"])
        self.outgoing_on_a(transfer["id"], "accepted")
        status, _, _ = http_json(
            self.a.http_port,
            "PUT",
            f"/api/outbox/{transfer['id']}/files/0",
            raw=content,
        )
        self.assertEqual(status, 200)

        self.a.stop()
        self.cores.remove(self.a)
        prefs = self.a.prefs
        revived = AirShareCore(
            preferences=prefs,
            download_dir=self.a.download_dir,
            discovery_port=free_udp_port(),
            http_port=0,
            auto_open_browser=False,
        )
        self.cores.append(revived)
        revived.start()
        state = self.state(revived)
        self.assertTrue(any(item["id"] == transfer["id"] for item in state["history"]))


if __name__ == "__main__":
    unittest.main()
