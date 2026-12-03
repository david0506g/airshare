"""Threaded HTTP server, JSON API and zero-build web client hosting."""

from __future__ import annotations

import http.client
import json
import logging
import mimetypes
import os
import re
import socket
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, quote, unquote, urlparse

from .config import MAX_JSON_BODY
from .core import AirShareCore, AuthError, ServiceError
from .qr import qr_png
from .util import clamp_text, clean_device_name, json_dumps, local_ipv4_addresses

log = logging.getLogger("airshare.http")

WEB_ROOT = Path(__file__).with_name("web")
COOKIE_NAME = "airshare_session"
UPLOAD_CHUNK = 256 * 1024
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


class AirShareHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, core: AirShareCore):
        self.core = core
        super().__init__(address, AirShareRequestHandler)

    def handle_error(self, request, client_address):
        import sys

        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class AirShareRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "AirShare"
    sys_version = ""
    timeout = 120

    # ------------------------------------------------------------------ plumbing
    @property
    def core(self) -> AirShareCore:
        return self.server.core  # type: ignore[attr-defined]

    @property
    def client_ip(self) -> str:
        return self.client_address[0]

    @property
    def is_local(self) -> bool:
        return self.core.auth.is_local(self.client_ip)

    def log_message(self, fmt, *args):
        path = self.path.split("?", 1)[0]
        log.info("%s %s %s", self.client_ip, self.command, path)

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _send(self, body: bytes, *, status: int = 200, content_type: str = "", headers: Optional[Dict[str, str]] = None):
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

    def _json(self, payload: Any, status: int = 200, headers: Optional[Dict[str, str]] = None):
        body = json_dumps(payload)
        merged = {"Cache-Control": "no-store"}
        if headers:
            merged.update(headers)
        self._send(body, status=status, content_type="application/json; charset=utf-8", headers=merged)

    def _error(self, message: str, status: int = 400, headers: Optional[Dict[str, str]] = None):
        self._json({"error": message, "status": status}, status=status, headers=headers)

    def _redirect(self, location: str, status: int = 303, headers: Optional[Dict[str, str]] = None):
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def _read_body(self, maximum: int) -> bytes:
        length_header = self.headers.get("Content-Length")
        if length_header:
            try:
                length = int(length_header)
            except ValueError:
                raise ServiceError("请求长度不正确", 400) from None
            if length < 0 or length > maximum:
                raise ServiceError("请求内容过大", 413)
            data = self.rfile.read(length)
            if len(data) != length:
                raise ServiceError("请求内容不完整", 400)
            return data
        if (self.headers.get("Transfer-Encoding") or "").lower() == "chunked":
            return self._read_chunked(maximum)
        return b""

    def _read_chunked(self, maximum: int) -> bytes:
        chunks = []
        total = 0
        while True:
            line = self.rfile.readline(1024).strip()
            try:
                size = int(line.split(b";", 1)[0], 16)
            except ValueError:
                raise ServiceError("分块请求格式不正确", 400) from None
            if size == 0:
                # Consume trailers.
                while True:
                    trailer = self.rfile.readline(1024)
                    if trailer in (b"\r\n", b"\n", b""):
                        break
                break
            total += size
            if total > maximum:
                raise ServiceError("请求内容过大", 413)
            chunk = self.rfile.read(size)
            if len(chunk) != size:
                raise ServiceError("请求内容不完整", 400)
            chunks.append(chunk)
            self.rfile.read(2)
        return b"".join(chunks)

    def _json_body(self, maximum: int = MAX_JSON_BODY) -> Dict[str, Any]:
        content_type = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise ServiceError("请求必须是 JSON", 415)
        raw = self._read_body(maximum)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeError):
            raise ServiceError("JSON 格式不正确", 400) from None
        if not isinstance(payload, dict):
            raise ServiceError("JSON 内容格式不正确", 400)
        return payload

    def _cookies(self) -> Dict[str, str]:
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except Exception:
            return {}
        return {key: morsel.value for key, morsel in cookie.items()}

    def _session_token(self) -> str:
        return self._cookies().get(COOKIE_NAME, "")

    def _authenticated(self) -> bool:
        return self.is_local or self.core.auth.refresh(self._session_token())

    def _cookie_header(self, token: str) -> str:
        return f"{COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000"

    def _require_admin(self) -> None:
        if not self._authenticated():
            raise AuthError("需要输入访问码", 401)

    def _require_local(self) -> None:
        if not self.is_local:
            raise ServiceError("这个操作只能在本机进行", 403)

    def _require_mutation(self) -> None:
        self._require_admin()
        if self.headers.get("X-AirShare-Request", "") != "1":
            raise ServiceError("缺少请求标记", 403)
        origin = self.headers.get("Origin")
        if origin:
            parsed = urlparse(origin)
            if parsed.scheme not in ("http",) or parsed.netloc.lower() != self.headers.get("Host", "").lower():
                raise ServiceError("请求来源不受信任", 403)

    def _host_allowed(self) -> bool:
        host = self.headers.get("Host", "")
        if not host:
            return True
        hostname = host
        if host.startswith("["):
            hostname = host[1:].split("]", 1)[0]
        elif host.count(":") == 1:
            hostname = host.rsplit(":", 1)[0]
        hostname = hostname.strip().strip(".").lower()
        if hostname in {"localhost", "127.0.0.1", "::1"}:
            return True
        allowed = {ip.lower() for ip in local_ipv4_addresses()}
        try:
            machine = socket.gethostname().split(".")[0].lower()
            allowed.add(machine)
            allowed.add(machine + ".local")
        except Exception:
            pass
        return hostname in allowed

    def _security_gate(self) -> bool:
        if not self._host_allowed():
            self._error("不受信任的主机名，请通过局域网 IP 访问", 421)
            return False
        return True

    # ------------------------------------------------------------------ HTTP verbs
    def do_GET(self):
        if not self._security_gate():
            return
        try:
            self._route_get(urlparse(self.path))
        except (AuthError, ServiceError) as exc:
            self._error(exc.message, exc.status)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            log.exception("Unhandled GET error: %s", self.path)
            self._error("服务器内部错误", 500)

    def do_POST(self):
        if not self._security_gate():
            return
        try:
            self._route_post(urlparse(self.path))
        except (AuthError, ServiceError) as exc:
            self.close_connection = True
            self._error(exc.message, exc.status)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            log.exception("Unhandled POST error: %s", self.path)
            self.close_connection = True
            self._error("服务器内部错误", 500)

    def do_PUT(self):
        if not self._security_gate():
            return
        try:
            self._route_put(urlparse(self.path))
        except (AuthError, ServiceError) as exc:
            self.close_connection = True
            self._error(exc.message, exc.status)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            log.exception("Unhandled PUT error: %s", self.path)
            self.close_connection = True
            self._error("服务器内部错误", 500)

    def do_DELETE(self):
        if not self._security_gate():
            return
        try:
            self._route_delete(urlparse(self.path))
        except (AuthError, ServiceError) as exc:
            self._error(exc.message, exc.status)
        except Exception:
            log.exception("Unhandled DELETE error: %s", self.path)
            self._error("服务器内部错误", 500)

    def do_HEAD(self):
        self.do_GET()

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Allow", "GET, POST, PUT, DELETE")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ------------------------------------------------------------------ routing
    def _route_get(self, parsed):
        path = parsed.path
        if path == "/api/public/info":
            self._json(self.core.public_info())
            return
        if path == "/api/session":
            token = self._session_token()
            authenticated = self.is_local or self.core.auth.validate(token)
            self._json(
                {
                    "authenticated": authenticated,
                    "local": self.is_local,
                    "needs_code": not authenticated,
                    "device_name": self.core.name,
                }
            )
            return
        if path == "/api/state":
            self._require_admin()
            self._json(self.core.state(local=self.is_local))
            return
        if path == "/join":
            self._handle_join(parsed)
            return
        if path == "/api/invite/qr.png":
            self._require_admin()
            self._send(
                qr_png(self.core.join_url()),
                content_type="image/png",
                headers={"Cache-Control": "no-store"},
            )
            return
        if path == "/api/guest/shares":
            self._json(self.core.guest_shares(self._bearer()))
            return
        match = re.fullmatch(r"/api/guest/shares/([A-Za-z0-9_]+)/files/(\d+)", path)
        if match:
            token = self._bearer()
            if not token:
                token = (parse_qs(parsed.query).get("token") or [""])[0]
            self._serve_guest_share_file(match.group(1), int(match.group(2)), token)
            return
        match = re.fullmatch(r"/api/incoming/([A-Za-z0-9_]+)/files/(\d+)/download", path)
        if match:
            self._require_admin()
            self._serve_download(match.group(1), int(match.group(2)))
            return
        match = re.fullmatch(r"/api/incoming/([A-Za-z0-9_]+)/download\.zip", path)
        if match:
            self._require_admin()
            self._serve_zip(match.group(1))
            return
        match = re.fullmatch(r"/api/peer/offers/([A-Za-z0-9_]+)", path)
        if match:
            self._peer_offer_status(match.group(1))
            return
        if path == "/api/version":
            self._json(self.core.public_info())
            return
        self._serve_static(path)

    def _route_post(self, parsed):
        path = parsed.path
        if path == "/api/session/unlock":
            self._unlock()
            return
        if path == "/api/session/lock":
            self._require_admin()
            token = self._session_token()
            if token:
                self.core.auth.revoke(token)
            self._json({"ok": True}, headers={"Set-Cookie": f"{COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"})
            return
        if path == "/api/peer/offers":
            # Only phone-browser offers are gated by the phone hub. Peer
            # computers must still be able to send files while the hub is closed.
            if (
                not self.is_local
                and self.headers.get("X-AirShare-Phone") == "1"
                and not self.core.phone_hub_is_active()
            ):
                raise ServiceError("电脑已关闭手机互传", 403)
            payload = self._json_body()
            result = self.core.receive_offer(self.client_ip, payload)
            self._json(result, status=201)
            return
        match = re.fullmatch(r"/api/peer/offers/([A-Za-z0-9_]+)/complete", path)
        if match:
            self._peer_complete(match.group(1))
            return
        match = re.fullmatch(r"/api/peer/offers/([A-Za-z0-9_]+)/cancel", path)
        if match:
            self._peer_cancel(match.group(1), parsed)
            return
        if path == "/api/phone-hub/open":
            self._require_admin()
            if not self.is_local:
                raise ServiceError("只能在本机打开手机互传", 403)
            self._json(self.core.open_phone_hub())
            return
        if path == "/api/phone-hub/touch":
            self._require_admin()
            if not self.is_local:
                raise ServiceError("只能在本机操作手机互传", 403)
            self.core.touch_phone_hub()
            self._json({"ok": True})
            return
        if path == "/api/phone-hub/close":
            self._require_admin()
            if not self.is_local:
                raise ServiceError("只能在本机操作手机互传", 403)
            self.core.close_phone_hub()
            self._json({"ok": True})
            return
        if path == "/api/guest/leave":
            payload = self._json_body()
            self.core.leave_guest(str(payload.get("token", "")))
            self._json({"ok": True})
            return
        if path == "/api/guest/register":
            self._require_admin()
            payload = self._json_body()
            name = clean_device_name(payload.get("name"), "手机")
            platform = clamp_text(payload.get("platform"), 40) or "手机"
            self._json(self.core.register_guest(name, platform, self.client_ip), status=201)
            return
        if path == "/api/guest/shares":
            self._require_admin()
            self._require_mutation()
            payload = self._json_body()
            self._json(
                self.core.create_guest_share(str(payload.get("guest_id", "")), payload.get("files")),
                status=201,
            )
            return
        if path == "/api/outbox":
            self._require_admin()
            self._require_mutation()
            if not self.is_local:
                raise ServiceError("扫码手机只能把文件发送到被扫码的这台电脑", 403)
            payload = self._json_body()
            result = self.core.create_outgoing(
                str(payload.get("peer_id", "")),
                payload.get("files"),
                clamp_text(payload.get("message"), 240),
            )
            self._json(result, status=201)
            return
        match = re.fullmatch(r"/api/outbox/([A-Za-z0-9_]+)/(retry|complete|cancel)", path)
        if match:
            self._require_admin()
            self._require_mutation()
            transfer_id, action = match.groups()
            if action == "retry":
                self._json(self.core.retry_outgoing(transfer_id))
            elif action == "cancel":
                self._json(self.core.cancel_outgoing(transfer_id))
            else:
                self._json(self.core.outgoing_complete(transfer_id))
            return
        match = re.fullmatch(r"/api/incoming/([A-Za-z0-9_]+)/(accept|decline|cancel)", path)
        if match:
            self._require_admin()
            self._require_mutation()
            transfer_id, action = match.groups()
            if action == "accept":
                self._json(self.core.accept_incoming(transfer_id))
            elif action == "cancel":
                self._json(self.core.cancel_incoming(transfer_id))
            else:
                self._json(self.core.decline_incoming(transfer_id))
            return
        match = re.fullmatch(r"/api/transfers/([A-Za-z0-9_]+)/reveal", path)
        if match:
            self._require_admin()
            self._require_local()
            self._require_mutation()
            self.core.reveal_transfer(match.group(1))
            self._json({"ok": True})
            return
        if path == "/api/config/downloads":
            self._require_admin()
            self._require_mutation()
            payload = self._json_body()
            self._json(self.core.set_download_dir(str(payload.get("path", ""))))
            return
        if path == "/api/rename":
            self._require_admin()
            self._require_mutation()
            payload = self._json_body()
            name = clean_device_name(payload.get("name"), "")
            if not name:
                raise ServiceError("设备名不能为空")
            self._json({"name": self.core.rename(name)})
            return
        if path == "/api/visibility":
            self._require_admin()
            self._require_mutation()
            payload = self._json_body()
            hidden = payload.get("hidden")
            if not isinstance(hidden, bool):
                raise ServiceError("hidden 必须是布尔值")
            self._json({"hidden": self.core.set_hidden(hidden)})
            return
        if path == "/api/open-downloads":
            self._require_admin()
            self._require_local()
            self._require_mutation()
            self.core.open_download_folder()
            self._json({"ok": True})
            return
        if path == "/api/peers/add":
            self._require_admin()
            self._require_mutation()
            payload = self._json_body()
            self._json({"peer": self.core.add_manual_peer(str(payload.get("address", "")))})
            return
        if path == "/api/peers/refresh":
            self._require_admin()
            self._require_mutation()
            self.core.refresh_peers()
            self._json({"ok": True})
            return
        self._error("接口不存在", 404)

    def _route_put(self, parsed):
        path = parsed.path
        match = re.fullmatch(r"/api/guest/shares/([A-Za-z0-9_]+)/files/(\d+)", path)
        if match:
            self._require_admin()
            self._require_mutation()
            self._handle_guest_share_upload(match.group(1), int(match.group(2)))
            return
        match = re.fullmatch(r"/api/outbox/([A-Za-z0-9_]+)/files/(\d+)", path)
        if match:
            self._require_admin()
            self._require_mutation()
            self._handle_outgoing_upload(match.group(1), int(match.group(2)))
            return
        match = re.fullmatch(r"/api/peer/offers/([A-Za-z0-9_]+)/files/(\d+)", path)
        if match:
            self._handle_incoming_upload(match.group(1), int(match.group(2)))
            return
        self._error("接口不存在", 404)

    def _route_delete(self, parsed):
        match = re.fullmatch(r"/api/peers/([A-Za-z0-9_]+)", parsed.path)
        if match:
            self._require_admin()
            self._require_mutation()
            self.core.remove_peer(match.group(1))
            self._json({"ok": True})
            return
        self._error("接口不存在", 404)

    # ------------------------------------------------------------------ auth
    def _unlock(self):
        payload = self._json_body(4096)
        code = str(payload.get("code", ""))
        token = self.core.auth.unlock(self.client_ip, code)
        self._json(
            {"ok": True, "authenticated": True},
            headers={"Set-Cookie": self._cookie_header(token)},
        )

    def _handle_join(self, parsed):
        query = parse_qs(parsed.query)
        code = (query.get("code") or [""])[0]
        hub = (query.get("hub") or [""])[0]
        if not self.core.phone_hub_accepts(hub):
            self._redirect("/?join=closed")
            return
        if not code:
            self._redirect("/?join=missing")
            return
        try:
            token = self.core.auth.unlock(self.client_ip, code)
        except (AuthError, ServiceError):
            self._redirect("/?join=invalid")
            return
        self._redirect("/", headers={"Set-Cookie": self._cookie_header(token)})

    # ------------------------------------------------------------------ peer API
    def _bearer(self) -> str:
        header = self.headers.get("Authorization", "")
        if header.lower().startswith("bearer "):
            return header[7:].strip()
        return ""

    def _peer_offer_status(self, transfer_id: str):
        result = self.core.incoming_status(transfer_id, self._bearer())
        self._json(result)

    def _peer_complete(self, transfer_id: str):
        token = self._bearer()
        result = self.core.complete_incoming(transfer_id, token, self.client_ip)
        self._json(result)

    def _peer_cancel(self, transfer_id: str, parsed):
        token = self._bearer()
        result = self.core.cancel_remote_offer(transfer_id, token)
        self._json(result)

    def _handle_guest_share_upload(self, share_id: str, index: int):
        if (self.headers.get("Transfer-Encoding") or "").lower() == "chunked":
            raise ServiceError("需要 Content-Length 上传", 411)
        length = self._content_length(required=True)
        item, part = self.core.begin_guest_share_upload(share_id, index, length)
        received = 0
        try:
            with part.open("wb") as fh:
                while received < item.size:
                    chunk = self.rfile.read(min(UPLOAD_CHUNK, item.size - received))
                    if not chunk:
                        raise ServiceError("上传连接中断", 400)
                    fh.write(chunk)
                    received += len(chunk)
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except OSError:
                    pass
            result = self.core.finish_guest_share_upload(share_id, index, part)
            self._json({"ok": True, "share": result})
        except Exception:
            self._try_unlink(part)
            raise

    def _serve_guest_share_file(self, share_id: str, index: int, token: str):
        path = self.core.guest_share_file(share_id, index, token)
        from urllib.parse import quote
        display_name = path.name
        prefix, sep, rest = display_name.partition("-")
        if sep and prefix.isdigit() and rest:
            display_name = rest
        headers = {
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(display_name)}",
            "Content-Type": "application/octet-stream",
            "Cache-Control": "no-store",
        }
        self._send(path.read_bytes(), content_type="application/octet-stream", headers=headers)

    def _handle_incoming_upload(self, transfer_id: str, index: int):
        token = self._bearer()
        if (self.headers.get("Transfer-Encoding") or "").lower() == "chunked":
            raise ServiceError("需要 Content-Length 上传", 411)
        content_length = self._content_length(required=True)
        item, dest = self.core.begin_incoming_upload(transfer_id, index, token, content_length)
        expected = item.size
        part = dest.with_name(f".{dest.name}.airshare-part")
        if part.exists():
            try:
                part.unlink()
            except OSError:
                raise ServiceError("无法清理旧的临时文件", 500) from None
        received = 0
        last_update = 0.0
        try:
            with part.open("wb") as fh:
                while received < expected:
                    chunk = self.rfile.read(min(UPLOAD_CHUNK, expected - received))
                    if not chunk:
                        raise ServiceError("上传连接中断", 400)
                    fh.write(chunk)
                    received += len(chunk)
                    now = time.monotonic()
                    if now - last_update > 0.12:
                        self.core.update_incoming_progress(transfer_id, index, received)
                        last_update = now
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except OSError:
                    pass
            self.core.update_incoming_progress(transfer_id, index, received)
            public, all_done = self.core.finish_incoming_file(transfer_id, index, part)
            self._json({"ok": True, "all_done": all_done, "transfer": public})
        except (ServiceError, AuthError):
            self._try_unlink(part)
            self.core.fail_incoming_upload(transfer_id, index, "文件接收中断")
            raise
        except (BrokenPipeError, ConnectionResetError):
            self._try_unlink(part)
            self.core.fail_incoming_upload(transfer_id, index, "上传连接中断")
            self.close_connection = True
            raise
        except Exception:
            log.exception("Incoming file write failed")
            self._try_unlink(part)
            self.core.fail_incoming_upload(transfer_id, index, "文件写入失败")
            raise ServiceError("文件写入失败", 500) from None

    def _handle_outgoing_upload(self, transfer_id: str, index: int):
        if (self.headers.get("Transfer-Encoding") or "").lower() == "chunked":
            raise ServiceError("需要 Content-Length 上传", 411)
        content_length = self._content_length(required=True)
        transfer = self.core.get_transfer(transfer_id)
        if not transfer or transfer.direction != "out":
            raise ServiceError("传输不存在", 404)
        if index < 0 or index >= len(transfer.files):
            raise ServiceError("文件序号不正确", 404)
        expected = transfer.files[index].size
        if content_length != expected:
            raise ServiceError("上传文件大小不一致", 400)
        ctx = self.core.begin_outgoing_upload(transfer_id, index)
        remote_path = f"/api/peer/offers/{ctx.remote_id}/files/{ctx.index}"
        conn = None
        try:
            conn = http.client.HTTPConnection(ctx.address, ctx.port, timeout=120)
            conn.putrequest("PUT", remote_path, skip_accept_encoding=True)
            conn.putheader("Host", f"{ctx.address}:{ctx.port}")
            conn.putheader("Authorization", f"Bearer {ctx.remote_token}")
            conn.putheader("Content-Type", "application/octet-stream")
            conn.putheader("Content-Length", str(expected))
            conn.putheader("Connection", "close")
            conn.endheaders()
            sent = 0
            last_update = 0.0
            while sent < expected:
                chunk = self.rfile.read(min(UPLOAD_CHUNK, expected - sent))
                if not chunk:
                    raise OSError("浏览器上传中断")
                conn.send(chunk)
                sent += len(chunk)
                now = time.monotonic()
                if now - last_update > 0.12:
                    self.core.update_outgoing_progress(transfer_id, index, sent)
                    last_update = now
            self.core.update_outgoing_progress(transfer_id, index, sent)
            response = conn.getresponse()
            response_body = response.read(65536)
            if response.status >= 400:
                try:
                    parsed = json.loads(response_body.decode("utf-8"))
                    message = str(parsed.get("error", ""))
                except Exception:
                    message = ""
                raise OSError(message or f"对方设备返回 HTTP {response.status}")
            result = self.core.finish_outgoing_file(transfer_id, index)
            self._json({"ok": True, "transfer": result})
        except Exception as exc:
            self.close_connection = True
            message = str(exc)
            self.core.fail_outgoing_file(transfer_id, index, message[:180] or "发送中断")
            raise ServiceError(f"发送中断：{message[:120]}", 502) from exc
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _content_length(self, *, required: bool = False) -> int:
        raw = self.headers.get("Content-Length")
        if not raw:
            if required:
                raise ServiceError("缺少 Content-Length", 411)
            return 0
        try:
            value = int(raw)
        except ValueError:
            raise ServiceError("Content-Length 不正确", 400) from None
        if value < 0:
            raise ServiceError("Content-Length 不正确", 400)
        return value

    def _serve_download(self, transfer_id: str, index: int):
        path = self.core.file_for_download(transfer_id, index)
        size = path.stat().st_size
        name = path.name
        quoted = quote(name)
        ascii_name = re.sub(r"[^A-Za-z0-9._ -]", "_", name) or "file"
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(size))
        self.send_header(
            "Content-Disposition",
            f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted}",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "private, no-store")
        self.end_headers()
        if self.command == "HEAD":
            return
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def _serve_zip(self, transfer_id: str):
        archive_path, archive_name = self.core.zip_for_download(transfer_id)
        try:
            size = archive_path.stat().st_size
            ascii_name = re.sub(r"[^A-Za-z0-9._ -]", "_", archive_name) or "airshare.zip"
            quoted = quote(archive_name)
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(size))
            self.send_header(
                "Content-Disposition",
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted}",
            )
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, no-store")
            self.end_headers()
            if self.command != "HEAD":
                with archive_path.open("rb") as fh:
                    while True:
                        chunk = fh.read(1024 * 1024)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
        finally:
            try:
                archive_path.unlink()
            except OSError:
                pass

    # ------------------------------------------------------------------ static files
    def _serve_static(self, path: str):
        if path in ("/", "/index.html"):
            file_path = WEB_ROOT / "index.html"
        elif path == "/favicon.ico":
            file_path = WEB_ROOT / "icons" / "icon.svg"
        elif path.startswith("/static/"):
            relative = unquote(path[len("/static/") :])
            candidate = (WEB_ROOT / relative).resolve()
            try:
                candidate.relative_to(WEB_ROOT.resolve())
            except ValueError:
                self._error("文件不存在", 404)
                return
            file_path = candidate
        else:
            self._error("页面不存在", 404)
            return
        if not file_path.is_file():
            self._error("文件不存在", 404)
            return
        content_type = STATIC_TYPES.get(file_path.suffix.lower())
        if not content_type:
            content_type = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        try:
            body = file_path.read_bytes()
        except OSError:
            self._error("无法读取文件", 500)
            return
        # A local app can be updated in place. Do not let WebKit keep a stale
        # CSS/JS bundle that no longer matches the native shell or UI code.
        no_cache_suffixes = {".html", ".webmanifest", ".css", ".js"}
        cache = "no-cache" if file_path.suffix.lower() in no_cache_suffixes else "public, max-age=3600"
        headers = {"Cache-Control": cache}
        if file_path.name == "index.html":
            headers["Cache-Control"] = "no-cache"
        self._send(body, content_type=content_type, headers=headers)

    @staticmethod
    def _try_unlink(path: Path):
        try:
            path.unlink()
        except OSError:
            pass
