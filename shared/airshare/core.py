"""AirShare core: identity, discovery, transfer orchestration and safety."""

from __future__ import annotations

import http.client
import json
import logging
import os
import secrets
import shutil
import threading
import time
import tempfile
import webbrowser
import zipfile
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from . import __version__
from .config import (
    DEFAULT_DISCOVERY_PORT,
    DEFAULT_HTTP_PORT,
    MAX_FILES,
    MAX_OFFER_BYTES,
    OFFER_TTL,
    RECEIVE_START_TIMEOUT,
    RECEIVE_TTL,
    TRANSFER_IDLE_TIMEOUT,
    VERSION,
    Preferences,
    platform_label,
)
from .discovery import DiscoveryService, PeerRegistry
from .models import Transfer, TransferFile
from .util import (
    clean_device_name,
    clean_file_name,
    clamp_text,
    ip_tuple,
    local_ipv4_addresses,
    open_in_file_manager,
    safe_relative_path,
    unique_path,
)

log = logging.getLogger("airshare")

MAX_TOTAL_BYTES = 4 * 1024 * 1024 * 1024 * 1024  # 4 TiB safety rail
MAX_MESSAGE = 240
MAX_OFFERS_PER_MINUTE = 12
MAX_PENDING_OFFERS = 8
HISTORY_LIMIT = 100


class ServiceError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


class AuthError(ServiceError):
    def __init__(self, message: str = "需要访问码", status: int = 401):
        super().__init__(message, status)


def _is_loopback(address: str) -> bool:
    try:
        return ip_tuple(address).startswith("127.") or address == "::1"
    except Exception:
        return address in {"localhost", "::1"}


def _now() -> float:
    return time.time()


class SessionAuth:
    """Access-code gate plus in-memory browser sessions."""

    def __init__(self, access_code: str):
        self.access_code = access_code
        self._lock = threading.RLock()
        self._sessions: Dict[str, float] = {}
        self._failures: Dict[str, Deque[float]] = defaultdict(deque)
        self._blocked_until: Dict[str, float] = {}

    def is_local(self, address: str) -> bool:
        return _is_loopback(address)

    def allowed(self, address: str) -> Tuple[bool, float]:
        with self._lock:
            until = self._blocked_until.get(address, 0)
            now = _now()
            if until > now:
                return False, until - now
            return True, 0.0

    def unlock(self, address: str, code: str) -> str:
        if _is_loopback(address):
            return self._new_session()
        allowed, wait = self.allowed(address)
        if not allowed:
            raise AuthError(f"尝试次数过多，请 {int(wait) + 1} 秒后再试", 429)
        code = "".join(ch for ch in str(code or "") if ch.isdigit())
        if len(code) != len(self.access_code) or not secrets.compare_digest(code, self.access_code):
            with self._lock:
                failures = self._failures[address]
                now = _now()
                while failures and now - failures[0] > 300:
                    failures.popleft()
                failures.append(now)
                if len(failures) >= 5:
                    self._blocked_until[address] = now + 60
                    failures.clear()
            raise AuthError("访问码不正确")
        with self._lock:
            self._failures.pop(address, None)
            self._blocked_until.pop(address, None)
        return self._new_session()

    def _new_session(self) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._sessions[token] = _now()
        return token

    def validate(self, token: str) -> bool:
        if not token:
            return False
        with self._lock:
            return token in self._sessions

    def revoke(self, token: str) -> None:
        with self._lock:
            self._sessions.pop(token, None)

    def refresh(self, token: str) -> bool:
        with self._lock:
            if token not in self._sessions:
                return False
            self._sessions[token] = _now()
            return True


@dataclass
class UploadContext:
    transfer_id: str
    index: int
    expected_size: int
    remote_id: str
    remote_token: str
    address: str
    port: int
    peer_id: str
    peer_name: str


class AirShareCore:
    def __init__(
        self,
        *,
        preferences: Optional[Preferences] = None,
        download_dir: Optional[Path] = None,
        discovery_port: int = DEFAULT_DISCOVERY_PORT,
        http_port: int = DEFAULT_HTTP_PORT,
        access_code: str = "",
        auto_open_browser: bool = True,
        managed_service: bool = False,
        incoming_alert: Optional[Callable[[Any], None]] = None,
    ) -> None:
        self.prefs = preferences or Preferences(Path.home() / ".airshare", download_dir)
        self.download_dir = Path(download_dir).expanduser().resolve() if download_dir else self.prefs.download_dir
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.discovery_port = int(discovery_port)
        self.requested_http_port = int(http_port)
        self.http_port = self.requested_http_port
        self.auto_open_browser = auto_open_browser
        self.managed_service = managed_service
        self._incoming_alert = incoming_alert
        self.device_id = self.prefs.device_id
        self.name = self.prefs.name
        self.platform = platform_label()
        self.version = VERSION
        self.started_at = _now()
        self.hidden = bool(self.prefs.get("hidden", False))

        self.access_code = access_code or f"{secrets.randbelow(1_000_000):06d}"
        if not (len(self.access_code) == 6 and self.access_code.isdigit()):
            raise ValueError("访问码必须是 6 位数字")
        self.auth = SessionAuth(self.access_code)
        self.registry = PeerRegistry()
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._transfers: Dict[str, Transfer] = {}
        self._history: List[Dict[str, Any]] = []
        self._guests: Dict[str, Dict[str, Any]] = {}
        self._guest_shares: Dict[str, Dict[str, Any]] = {}
        self.phone_hub_active = False
        self.phone_hub_touched = 0.0
        self.phone_hub_token = ""
        self.phone_hub_opened_at = 0.0
        self.guest_share_dir = self.prefs.home / "phone-shares"
        try:
            self.guest_share_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self._offer_times: Dict[str, Deque[float]] = defaultdict(deque)
        self._server = None
        self._server_thread: Optional[threading.Thread] = None
        self._discovery: Optional[DiscoveryService] = None
        self._sweeper: Optional[threading.Thread] = None
        self._manual_thread: Optional[threading.Thread] = None
        self._load_history()

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        from .server import AirShareHTTPServer

        try:
            self._server = AirShareHTTPServer(("0.0.0.0", self.requested_http_port), self)
        except OSError:
            if self.requested_http_port == 0:
                raise
            log.warning("Port %s is busy; choosing another port", self.requested_http_port)
            self._server = AirShareHTTPServer(("0.0.0.0", 0), self)
        self.http_port = int(self._server.server_address[1])
        self._server_thread = threading.Thread(
            target=self._server.serve_forever, name="airshare-http", daemon=True
        )
        self._server_thread.start()
        self._discovery = DiscoveryService(
            device_id=self.device_id,
            http_port=self.http_port,
            info_provider=self.public_info,
            port=self.discovery_port,
            registry=self.registry,
            visible_provider=lambda: not self.hidden,
        )
        try:
            self._discovery.start()
        except OSError as exc:
            log.warning("Discovery could not start: %s", exc)
            self._discovery = None
        self._sweeper = threading.Thread(target=self._sweep_loop, name="airshare-sweeper", daemon=True)
        self._sweeper.start()
        self._manual_thread = threading.Thread(
            target=self._restore_manual_peers, name="airshare-manual", daemon=True
        )
        self._manual_thread.start()
        if self.auto_open_browser:
            try:
                webbrowser.open(self.local_url)
            except Exception:
                pass
        log.info("AirShare listening at %s", self.local_url)

    def stop(self) -> None:
        self._stop.set()
        if self._discovery:
            self._discovery.stop()
        if self._server:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
        for thread in (self._server_thread, self._sweeper, self._manual_thread):
            if thread and thread.is_alive():
                thread.join(timeout=1.5)
        with self._lock:
            self._persist_history_locked()

    @property
    def local_url(self) -> str:
        return f"http://127.0.0.1:{self.http_port}/"

    @property
    def join_code(self) -> str:
        return self.access_code

    def lan_addresses(self) -> List[str]:
        return local_ipv4_addresses()

    def join_url(self, address: Optional[str] = None, hub_token: Optional[str] = None) -> str:
        addresses = self.lan_addresses()
        ip = address or (addresses[0] if addresses else "127.0.0.1")
        token = hub_token if hub_token is not None else self.phone_hub_token
        suffix = f"&hub={token}" if token else ""
        return f"http://{ip}:{self.http_port}/join?code={self.access_code}{suffix}"

    def lan_urls(self, hub_token: Optional[str] = None) -> List[Dict[str, str]]:
        token = hub_token if hub_token is not None else self.phone_hub_token
        suffix = f"&hub={token}" if token else ""
        return [
            {
                "address": ip,
                "url": f"http://{ip}:{self.http_port}/",
                "join_url": f"http://{ip}:{self.http_port}/join?code={self.access_code}{suffix}",
            }
            for ip in self.lan_addresses()
        ]

    # ------------------------------------------------------------------ public info
    def public_info(self) -> Dict[str, Any]:
        return {
            "app": "AirShare",
            "version": self.version,
            "protocol": 1,
            "device_id": self.device_id,
            "id": self.device_id,
            "name": self.name,
            "platform": self.platform,
            "http_port": self.http_port,
            "port": self.http_port,
        }

    def set_download_dir(self, path: str) -> Dict[str, Any]:
        """Change the live receive directory without restarting the backend."""
        if not path or not str(path).strip():
            raise ServiceError("接收文件夹不能为空", 400)
        candidate = Path(str(path).strip()).expanduser()
        if os.name == "nt":
            resolved = candidate.resolve()
            folded = str(resolved).casefold()
            forbidden = [
                os.environ.get("WINDIR", r"C:\Windows"),
                os.environ.get("ProgramFiles", r"C:\Program Files"),
                os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                os.environ.get("ProgramData", r"C:\ProgramData"),
            ]
            for root in forbidden:
                if not root:
                    continue
                prefix = str(Path(root).resolve()).casefold().rstrip("\\") + "\\"
                if folded.startswith(prefix):
                    raise ServiceError("不能把 SYSTEM 服务的接收目录设到系统目录", 400)
            if len(resolved.parts) <= 1:
                raise ServiceError("不能把接收目录设为磁盘根目录", 400)
        try:
            candidate.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ServiceError(f"无法创建接收文件夹：{exc}", 400) from exc
        candidate = candidate.resolve()
        if not candidate.is_dir():
            raise ServiceError("所选路径不是文件夹", 400)
        probe = candidate / f".airshare-write-{secrets.token_hex(4)}"
        try:
            probe.write_bytes(b"")
            probe.unlink()
        except OSError as exc:
            raise ServiceError(f"接收文件夹不可写：{exc}", 400) from exc
        with self._lock:
            self.download_dir = candidate
        return {
            "download_dir": str(candidate),
            "download_dir_name": candidate.name,
        }

    # ------------------------------------------------------------------ phone guests
    def open_phone_hub(self) -> Dict[str, Any]:
        with self._lock:
            now = _now()
            self.phone_hub_active = True
            self.phone_hub_touched = now
            self.phone_hub_opened_at = now
            self.phone_hub_token = f"{int(now)}-{secrets.token_hex(5)}"
            return self._phone_hub_public_locked()

    def touch_phone_hub(self) -> None:
        with self._lock:
            if self.phone_hub_active:
                self.phone_hub_touched = _now()

    def phone_hub_is_active(self) -> bool:
        with self._lock:
            return self._phone_hub_is_active_locked()

    def phone_hub_accepts(self, token: str) -> bool:
        with self._lock:
            return (
                self._phone_hub_is_active_locked()
                and bool(token)
                and secrets.compare_digest(str(self.phone_hub_token), str(token))
            )

    def _phone_hub_is_active_locked(self) -> bool:
        if not self.phone_hub_active:
            return False
        # If the host page/window disappears without its close callback, stop
        # accepting phones shortly after its last heartbeat.
        if _now() - self.phone_hub_touched > 8:
            self._close_phone_hub_locked()
            return False
        return True

    def _phone_hub_public_locked(self) -> Dict[str, Any]:
        return {
            "active": True,
            "token": self.phone_hub_token,
            "opened_at": self.phone_hub_opened_at,
            "access_code": self.access_code,
            "join_url": self.join_url(self.lan_addresses()[0] if self.lan_addresses() else "127.0.0.1", self.phone_hub_token),
            "lan_urls": self.lan_urls(self.phone_hub_token),
        }

    def _close_phone_hub_locked(self) -> None:
        self.phone_hub_active = False
        self.phone_hub_touched = 0.0
        self.phone_hub_token = ""
        self.phone_hub_opened_at = 0.0
        self.phone_hub_token = ""
        self.phone_hub_opened_at = 0.0
        self._guests.clear()
        for share in self._guest_shares.values():
            try:
                shutil.rmtree(share.get("dir"), ignore_errors=True)
            except Exception:
                pass
        self._guest_shares.clear()

    def close_phone_hub(self) -> None:
        with self._lock:
            self._close_phone_hub_locked()

    def leave_guest(self, token: str) -> None:
        with self._lock:
            guest = self._guest_by_token_locked(token)
            if not guest:
                return
            guest_id = guest["id"]
            self._guests.pop(guest_id, None)
            for share_id, share in list(self._guest_shares.items()):
                if share["guest_id"] == guest_id:
                    try:
                        shutil.rmtree(share.get("dir"), ignore_errors=True)
                    except Exception:
                        pass
                    self._guest_shares.pop(share_id, None)

    def register_guest(self, name: str, platform: str, address: str) -> Dict[str, Any]:
        now = _now()
        guest_id = "guest_" + secrets.token_hex(6)
        token = secrets.token_urlsafe(24)
        with self._lock:
            if not self._phone_hub_is_active_locked():
                raise ServiceError("手机互传窗口未打开，请先在电脑上打开“手机互传”", 409)
            self._guests[guest_id] = {
                "id": guest_id,
                "name": clean_device_name(name, "手机"),
                "platform": clamp_text(platform, 40) or "手机",
                "address": address,
                "token": token,
                "last_seen": now,
            }
            # Keep the in-memory guest registry bounded.
            stale = [
                gid for gid, guest in self._guests.items()
                if now - float(guest.get("last_seen", 0)) > 3600
            ]
            for gid in stale:
                self._guests.pop(gid, None)
        return {"guest_id": guest_id, "token": token}

    def _guest_by_token_locked(self, token: str) -> Optional[Dict[str, Any]]:
        if not token:
            return None
        for guest in self._guests.values():
            if secrets.compare_digest(str(guest.get("token", "")), token):
                guest["last_seen"] = _now()
                return guest
        return None

    def _guest_public(self, guest: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": guest["id"],
            "name": guest["name"],
            "platform": guest["platform"],
            "online": _now() - float(guest.get("last_seen", 0)) < 180,
        }

    def phone_guests(self) -> List[Dict[str, Any]]:
        with self._lock:
            if not self._phone_hub_is_active_locked():
                return []
            return [
                self._guest_public(guest)
                for guest in self._guests.values()
                if _now() - float(guest.get("last_seen", 0)) < 15
            ]

    def create_guest_share(self, guest_id: str, files_payload: Any) -> Dict[str, Any]:
        files = self._validate_file_payload(files_payload)
        with self._lock:
            if not self._phone_hub_is_active_locked():
                raise ServiceError("手机互传窗口未打开", 409)
            guest = self._guests.get(guest_id)
            if not guest:
                raise ServiceError("手机连接已失效，请重新扫码", 404)
            share_id = "share_" + secrets.token_hex(6)
            share_dir = self.guest_share_dir / share_id
            share_dir.mkdir(parents=True, exist_ok=True)
            for item in files:
                destination = share_dir / f"{item.index}-{item.name}"
                item.dest_path = str(destination)
            share = {
                "id": share_id,
                "guest_id": guest_id,
                "guest_name": guest["name"],
                "files": files,
                "status": "pending",
                "created_at": _now(),
                "updated_at": _now(),
                "dir": share_dir,
            }
            self._guest_shares[share_id] = share
            return self._guest_share_public(share)

    def _guest_share_public(self, share: Dict[str, Any]) -> Dict[str, Any]:
        files = share["files"]
        total = sum(item.size for item in files)
        done = sum(item.size for item in files if item.status == "done")
        return {
            "id": share["id"],
            "guest_id": share["guest_id"],
            "guest_name": share["guest_name"],
            "status": share["status"],
            "created_at": share["created_at"],
            "updated_at": share["updated_at"],
            "total_size": total,
            "transferred": done,
            "progress": int(done * 100 / total) if total else (100 if share["status"] == "completed" else 0),
            "file_count": len(files),
            "files": [item.public() for item in files],
        }

    def begin_guest_share_upload(self, share_id: str, index: int, length: int):
        with self._lock:
            share = self._guest_shares.get(share_id)
            if not share:
                raise ServiceError("分享不存在", 404)
            if share["status"] not in {"pending", "uploading"}:
                raise ServiceError("这次分享已经结束", 409)
            if index < 0 or index >= len(share["files"]):
                raise ServiceError("文件序号不正确", 404)
            item = share["files"][index]
            if not item.dest_path:
                raise ServiceError("分享路径不存在", 500)
            if length != item.size:
                raise ServiceError("上传文件大小不一致", 400)
            share["status"] = "uploading"
            share["updated_at"] = _now()
            destination = Path(item.dest_path)
            part = destination.with_name("." + destination.name + ".airshare-part")
            try:
                part.unlink()
            except OSError:
                pass
            return item, part

    def finish_guest_share_upload(self, share_id: str, index: int, part: Path) -> Dict[str, Any]:
        with self._lock:
            share = self._guest_shares.get(share_id)
            if not share:
                raise ServiceError("分享不存在", 404)
            item = share["files"][index]
            destination = Path(item.dest_path)
            os.replace(part, destination)
            item.status = "done"
            item.received = item.size
            share["updated_at"] = _now()
            if all(f.status == "done" for f in share["files"]):
                share["status"] = "completed"
            return self._guest_share_public(share)

    def guest_shares(self, token: str) -> List[Dict[str, Any]]:
        with self._lock:
            if not self._phone_hub_is_active_locked():
                raise AuthError("电脑已关闭手机互传", 401)
            guest = self._guest_by_token_locked(token)
            if not guest:
                raise AuthError("手机连接已失效，请重新扫码", 401)
            shares = [
                self._guest_share_public(share)
                for share in self._guest_shares.values()
                if share["guest_id"] == guest["id"]
            ]
            shares.sort(key=lambda item: item["created_at"], reverse=True)
            return shares

    def guest_share_file(self, share_id: str, index: int, token: str) -> Path:
        with self._lock:
            if not self._phone_hub_is_active_locked():
                raise AuthError("电脑已关闭手机互传", 401)
            guest = self._guest_by_token_locked(token)
            if not guest:
                raise AuthError("手机连接已失效，请重新扫码", 401)
            share = self._guest_shares.get(share_id)
            if not share or share["guest_id"] != guest["id"]:
                raise ServiceError("分享不存在", 404)
            if index < 0 or index >= len(share["files"]):
                raise ServiceError("文件不存在", 404)
            item = share["files"][index]
            if item.status != "done" or not item.dest_path:
                raise ServiceError("文件还没有准备好", 409)
            path = Path(item.dest_path)
            try:
                resolved = path.resolve(strict=True)
                base = Path(share["dir"]).resolve()
            except OSError:
                raise ServiceError("文件不存在", 404) from None
            if base not in resolved.parents:
                raise ServiceError("文件路径无效", 403)
            return resolved

    def state(self, *, local: bool) -> Dict[str, Any]:
        with self._lock:
            peers = [peer.public() for peer in self.registry.snapshot()]
            active = [t.public() for t in sorted(self._transfers.values(), key=lambda x: x.created_at, reverse=True)]
            history = []
            for entry in self._history[:HISTORY_LIMIT]:
                item = Transfer.from_archive(entry)
                live = self._transfers.get(str(item.get("id", "")))
                item["downloadable"] = bool(
                    live
                    and live.direction == "in"
                    and live.status == "completed"
                    and all(f.status == "done" and f.dest_path for f in live.files)
                )
                save_dir = str(entry.get("save_dir", ""))
                item["can_reveal"] = bool(save_dir and Path(save_dir).exists())
                history.append(item)
        incoming = [item for item in active if item["direction"] == "in"]
        outgoing = [item for item in active if item["direction"] == "out"]
        # Pending confirmations first, then most recent activity.
        incoming.sort(key=lambda x: (x["status"] != "pending", -x["updated_at"]))
        if not local:
            # The scanned phone must not see or answer the host's transfer queue.
            peers = []
            incoming = []
            outgoing = []
            history = []
        device = {
            "id": self.device_id,
            "name": self.name,
            "platform": self.platform,
            "version": self.version,
            "download_dir_name": self.download_dir.name,
            "local_url": self.local_url,
            "lan_urls": self.lan_urls(self.phone_hub_token if self.phone_hub_active else "") if local else [],
            "access_code": self.access_code if local else None,
            "join_url": self.join_url(hub_token=self.phone_hub_token if self.phone_hub_active else "") if local else None,
            "managed_service": self.managed_service,
            "hidden": self.hidden,
            "started_at": self.started_at,
        }
        return {
            "app": {"name": "AirShare", "version": __version__},
            "device": device,
            "peers": peers,
            "phones": self.phone_guests() if local else [],
            "incoming": incoming,
            "outgoing": outgoing,
            "history": history,
            "limits": {"max_files": MAX_FILES, "max_offer_mb": MAX_OFFER_BYTES // (1024 * 1024)},
            "discovery_error": self._discovery.last_error if self._discovery else "设备发现未启动",
            "local": local,
        }

    # ------------------------------------------------------------------ preferences / peers
    def rename(self, name: str) -> str:
        cleaned = clean_device_name(name, self.name)
        with self._lock:
            self.name = cleaned
            self.prefs.name = cleaned
        if self._discovery:
            self._discovery.announce_now()
        return cleaned

    def set_hidden(self, hidden: bool) -> bool:
        with self._lock:
            self.hidden = bool(hidden)
            self.prefs.set("hidden", self.hidden)
            discovery = self._discovery
        if discovery:
            if self.hidden:
                discovery.go_offline_now()
            else:
                discovery.announce_now()
        log.info("Stealth mode %s", "enabled" if self.hidden else "disabled")
        return self.hidden

    def refresh_peers(self) -> None:
        if self._discovery:
            self._discovery.announce_now()
        ports = set()
        for peer in self.registry.snapshot():
            if peer.manual:
                ports.add(peer.manual_address)
        for endpoint in ports:
            self._ping_manual(endpoint, persist=False)

    def add_manual_peer(self, address: str) -> Dict[str, Any]:
        raw = str(address or "").strip()
        if not raw:
            raise ServiceError("请输入设备地址，例如 192.168.1.20:47824")
        host, port = self._parse_endpoint(raw)
        try:
            info = self._fetch_public_info(host, port)
        except Exception as exc:
            raise ServiceError(f"无法连接 {host}:{port}，请确认对方 AirShare 已启动") from exc
        if str(info.get("device_id", "")) == self.device_id:
            raise ServiceError("这是本机，不需要添加")
        peer = self.registry.add_manual(
            device_id=str(info.get("device_id", ""))[:80],
            name=clean_device_name(info.get("name"), "未命名设备"),
            platform=str(info.get("platform", ""))[:20],
            version=str(info.get("version", ""))[:20],
            address=host,
            port=port,
        )
        endpoints = set(str(x) for x in self.prefs.get("manual_peers", []) if x)
        endpoints.add(f"{host}:{port}")
        self.prefs.set("manual_peers", sorted(endpoints)[-20:])
        return peer.public()

    def remove_peer(self, peer_id: str) -> None:
        peer = self.registry.get(peer_id)
        if not peer:
            return
        if peer.manual_address or peer.manual:
            endpoints = {
                str(x) for x in self.prefs.get("manual_peers", []) if x and str(x) != peer.manual_address
            }
            self.prefs.set("manual_peers", sorted(endpoints))
        with self.registry._lock:  # intentional: removing a remembered endpoint
            self.registry._peers.pop(peer_id, None)

    def _parse_endpoint(self, raw: str) -> Tuple[str, int]:
        text = raw.strip()
        if "://" in text:
            text = text.split("://", 1)[1]
        text = text.split("/", 1)[0]
        if text.startswith("["):
            host, _, rest = text[1:].partition("]")
            port = int(rest[1:]) if rest.startswith(":") else DEFAULT_HTTP_PORT
        elif text.count(":") == 1:
            host, port_text = text.rsplit(":", 1)
            try:
                port = int(port_text)
            except ValueError:
                host, port = text, DEFAULT_HTTP_PORT
        else:
            host, port = text, DEFAULT_HTTP_PORT
        host = host.strip()
        if not host or not 0 < port < 65536:
            raise ServiceError("设备地址格式不正确")
        return host, port

    def _fetch_public_info(self, host: str, port: int) -> Dict[str, Any]:
        conn = http.client.HTTPConnection(host, port, timeout=5)
        try:
            conn.request("GET", "/api/public/info", headers={"Accept": "application/json"})
            response = conn.getresponse()
            body = response.read(1024 * 1024)
            if response.status != 200:
                raise OSError(f"HTTP {response.status}")
            data = json.loads(body.decode("utf-8"))
            if not isinstance(data, dict) or not data.get("device_id"):
                raise OSError("不是 AirShare 服务")
            return data
        finally:
            conn.close()

    def _ping_manual(self, endpoint: str, persist: bool = True) -> None:
        try:
            host, port = self._parse_endpoint(endpoint)
            info = self._fetch_public_info(host, port)
            if str(info.get("device_id")) == self.device_id:
                return
            self.registry.add_manual(
                device_id=str(info.get("device_id", ""))[:80],
                name=clean_device_name(info.get("name"), "未命名设备"),
                platform=str(info.get("platform", ""))[:20],
                version=str(info.get("version", ""))[:20],
                address=host,
                port=port,
            )
            if persist:
                endpoints = set(str(x) for x in self.prefs.get("manual_peers", []) if x)
                endpoints.add(endpoint)
                self.prefs.set("manual_peers", sorted(endpoints)[-20:])
        except Exception:
            log.debug("Manual peer refresh failed: %s", endpoint)

    def _restore_manual_peers(self) -> None:
        self._stop.wait(0.8)
        for endpoint in list(self.prefs.get("manual_peers", [])):
            if self._stop.is_set():
                break
            self._ping_manual(str(endpoint), persist=False)

    # ------------------------------------------------------------------ outgoing
    def create_outgoing(self, peer_id: str, files_payload: Any, message: str = "") -> Dict[str, Any]:
        peer = self.registry.get(str(peer_id or ""))
        if not peer:
            raise ServiceError("没有找到这台设备，请刷新附近设备", 404)
        if not peer.is_online():
            raise ServiceError("这台设备暂时离线，请稍后再试", 409)
        files = self._validate_file_payload(files_payload)
        message = clamp_text(message, MAX_MESSAGE)
        transfer = Transfer(
            id="out_" + secrets.token_hex(6),
            direction="out",
            peer_id=peer.id,
            peer_name=peer.name,
            peer_platform=peer.platform,
            peer_address=peer.manual_address or peer.address,
            files=files,
            message=message,
            status="starting",
        )
        with self._lock:
            self._transfers[transfer.id] = transfer
        thread = threading.Thread(
            target=self._run_outgoing_offer,
            args=(transfer.id, peer.address, peer.port),
            name=f"airshare-offer-{transfer.id}",
            daemon=True,
        )
        thread.start()
        return transfer.public()

    def _validate_file_payload(self, payload: Any) -> List[TransferFile]:
        if not isinstance(payload, list) or not payload:
            raise ServiceError("请选择至少一个文件")
        if len(payload) > MAX_FILES:
            raise ServiceError(f"一次最多发送 {MAX_FILES} 个文件")
        files: List[TransferFile] = []
        total = 0
        for index, item in enumerate(payload):
            if not isinstance(item, dict):
                raise ServiceError("文件信息格式不正确")
            try:
                size = int(item.get("size", -1))
            except (TypeError, ValueError):
                raise ServiceError("文件大小不正确") from None
            if size < 0 or size > MAX_TOTAL_BYTES:
                raise ServiceError("文件大小超出限制")
            total += size
            if total > MAX_TOTAL_BYTES:
                raise ServiceError("文件总大小超出限制")
            fallback_name = clean_file_name(item.get("name") or "file")
            relative = safe_relative_path(
                item.get("relative_path") or item.get("name") or fallback_name,
                fallback_name,
            )
            name = clean_file_name(item.get("name") or relative.name)
            files.append(
                TransferFile(
                    index=index,
                    name=name,
                    relative_path=str(relative),
                    size=size,
                )
            )
        return files

    def _run_outgoing_offer(self, transfer_id: str, address: str, port: int) -> None:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer:
                return
            payload = {
                "sender": {
                    "id": self.device_id,
                    "name": self.name,
                    "platform": self.platform,
                    "version": self.version,
                },
                "message": transfer.message,
                "files": [
                    {"name": item.name, "relative_path": item.relative_path, "size": item.size}
                    for item in transfer.files
                ],
            }
            transfer.status = "offering"
            transfer.updated_at = _now()
        try:
            response = self._peer_json(
                address,
                port,
                "POST",
                "/api/peer/offers",
                payload,
                timeout=10,
            )
            remote_id = str(response.get("id", ""))
            token = str(response.get("token", ""))
            if not remote_id or not token:
                raise OSError("对方返回了不完整的响应")
            with self._lock:
                transfer.remote_id = remote_id
                transfer.remote_token = token
                transfer.status = "waiting"
                transfer.expires_at = _now() + OFFER_TTL
                transfer.updated_at = _now()
        except Exception as exc:
            log.info("Offer to %s:%s failed: %s", address, port, exc)
            self._fail_transfer(transfer_id, f"无法联系对方设备：{self._friendly_network_error(exc)}")
            return

        deadline = _now() + OFFER_TTL
        transient_errors = 0
        while not self._stop.is_set() and _now() < deadline:
            if self._stop.wait(1.2):
                return
            with self._lock:
                current = self._transfers.get(transfer_id)
                if not current or current.status in {"completed", "declined", "canceled", "expired", "failed"}:
                    return
                remote_id, token = current.remote_id, current.remote_token
            try:
                status_payload = self._peer_json(
                    address,
                    port,
                    "GET",
                    f"/api/peer/offers/{remote_id}",
                    None,
                    token=token,
                    timeout=6,
                )
                transient_errors = 0
            except Exception:
                transient_errors += 1
                if transient_errors >= 5:
                    self._fail_transfer(transfer_id, "与对方设备的连接中断，接收请求已撤回")
                    return
                continue
            remote_status = str(status_payload.get("status", ""))
            if remote_status == "accepted":
                with self._lock:
                    transfer.status = "accepted"
                    transfer.accepted_at = _now()
                    transfer.expires_at = _now() + RECEIVE_TTL
                    transfer.updated_at = _now()
                return
            if remote_status == "declined":
                self._finish_transfer(transfer_id, "declined", "对方没有接收这次传输")
                return
            if remote_status == "expired":
                self._finish_transfer(transfer_id, "expired", "接收确认已超时")
                return
            if remote_status in {"canceled", "failed"}:
                self._finish_transfer(transfer_id, remote_status, "对方设备中止了传输")
                return
        self._finish_transfer(transfer_id, "expired", "对方在 5 分钟内没有确认接收")

    def retry_outgoing(self, transfer_id: str) -> Dict[str, Any]:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or transfer.direction != "out":
                raise ServiceError("传输不存在", 404)
            if transfer.status != "failed":
                raise ServiceError("这次传输无法重试", 409)
            if not transfer.remote_token or not transfer.remote_id:
                raise ServiceError("接收请求已经失效，请重新发送", 409)
            transfer.status = "accepted"
            transfer.error = ""
            transfer.updated_at = _now()
            for item in transfer.files:
                if item.status != "done":
                    item.status = "pending"
                    item.received = 0
                    item.error = ""
            return transfer.public()

    def begin_outgoing_upload(self, transfer_id: str, index: int) -> UploadContext:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or transfer.direction != "out":
                raise ServiceError("传输不存在", 404)
            if transfer.status not in {"accepted", "uploading", "failed"}:
                raise ServiceError("对方还没有确认接收", 409)
            if transfer.uploading_index is not None:
                raise ServiceError("已有文件正在发送，请稍候", 409)
            if index < 0 or index >= len(transfer.files):
                raise ServiceError("文件序号不正确", 404)
            item = transfer.files[index]
            if item.status == "done":
                raise ServiceError("这个文件已经发送完成", 409)
            peer = self.registry.get(transfer.peer_id)
            if not peer:
                raise ServiceError("设备已经离线，无法继续发送", 409)
            transfer.status = "uploading"
            transfer.uploading_index = index
            transfer.error = ""
            transfer.updated_at = _now()
            item.status = "uploading"
            item.received = 0
            item.error = ""
            return UploadContext(
                transfer_id=transfer.id,
                index=index,
                expected_size=item.size,
                remote_id=transfer.remote_id,
                remote_token=transfer.remote_token,
                address=peer.address,
                port=peer.port,
                peer_id=peer.id,
                peer_name=peer.name,
            )

    def update_outgoing_progress(self, transfer_id: str, index: int, sent: int) -> None:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or index >= len(transfer.files):
                return
            item = transfer.files[index]
            item.received = max(0, min(int(sent), item.size))
            transfer.updated_at = _now()

    def finish_outgoing_file(self, transfer_id: str, index: int) -> Dict[str, Any]:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or index >= len(transfer.files):
                raise ServiceError("传输不存在", 404)
            item = transfer.files[index]
            item.status = "done"
            item.received = item.size
            transfer.uploading_index = None
            transfer.updated_at = _now()
            all_done = all(entry.status == "done" for entry in transfer.files)
            if not all_done:
                transfer.status = "uploading"
            remote_id, token = transfer.remote_id, transfer.remote_token
            address, port = self._peer_route(transfer.peer_id)
        if all_done:
            # Receiver finalises when the last byte lands. This call is idempotent.
            try:
                self._peer_json(
                    address,
                    port,
                    "POST",
                    f"/api/peer/offers/{remote_id}/complete",
                    None,
                    token=token,
                    timeout=8,
                )
            except Exception as exc:
                log.debug("Remote completion acknowledgement failed: %s", exc)
            self._finish_transfer(transfer_id, "completed", "")
        return self.get_transfer(transfer_id).public()

    def fail_outgoing_file(self, transfer_id: str, index: int, message: str) -> None:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer:
                return
            if 0 <= index < len(transfer.files):
                item = transfer.files[index]
                if item.status != "done":
                    item.status = "failed"
                    item.error = message
            transfer.uploading_index = None
            transfer.status = "failed"
            transfer.error = message
            transfer.updated_at = _now()
            # Keep completed files; retry only sends the rest. Archive the
            # failure now so a closed sender page does not lose the record.
            self._archive_locked(transfer)

    def outgoing_complete(self, transfer_id: str) -> Dict[str, Any]:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer:
                raise ServiceError("传输不存在", 404)
            if transfer.status == "completed":
                return transfer.public()
            if not all(item.status == "done" for item in transfer.files):
                raise ServiceError("还有文件没有发送完成", 409)
            remote_id, token = transfer.remote_id, transfer.remote_token
            address, port = self._peer_route(transfer.peer_id)
        try:
            self._peer_json(
                address,
                port,
                "POST",
                f"/api/peer/offers/{remote_id}/complete",
                None,
                token=token,
                timeout=8,
            )
        except Exception:
            pass
        self._finish_transfer(transfer_id, "completed", "")
        return self.get_transfer(transfer_id).public()

    def cancel_outgoing(self, transfer_id: str) -> Dict[str, Any]:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or transfer.direction != "out":
                raise ServiceError("传输不存在", 404)
            if transfer.status in {"completed", "declined", "canceled", "expired"}:
                raise ServiceError("这次传输已经结束", 409)
            remote_id, token = transfer.remote_id, transfer.remote_token
            address, port = self._peer_route(transfer.peer_id)
        if remote_id and token:
            try:
                self._peer_json(
                    address,
                    port,
                    "POST",
                    f"/api/peer/offers/{remote_id}/cancel",
                    None,
                    token=token,
                    timeout=4,
                )
            except Exception:
                pass
        self._finish_transfer(transfer_id, "canceled", "已取消发送")
        return self.get_transfer(transfer_id).public()

    def _peer_route(self, peer_id: str) -> Tuple[str, int]:
        peer = self.registry.get(peer_id)
        if not peer:
            return "", 0
        return peer.address, peer.port

    # ------------------------------------------------------------------ incoming offers
    def receive_offer(self, remote_ip: str, payload: Any) -> Dict[str, Any]:
        if self.hidden:
            raise ServiceError("对方正在隐身，暂时不能接收文件", 403)
        if not isinstance(payload, dict):
            raise ServiceError("请求格式不正确")
        sender = payload.get("sender")
        if not isinstance(sender, dict):
            raise ServiceError("缺少发送方信息")
        sender_id = str(sender.get("id", ""))[:80]
        if not sender_id:
            raise ServiceError("发送方身份无效")
        if sender_id == self.device_id:
            raise ServiceError("不能发送给本机")
        now = _now()
        with self._lock:
            times = self._offer_times[remote_ip]
            while times and now - times[0] > 60:
                times.popleft()
            if len(times) >= MAX_OFFERS_PER_MINUTE:
                raise ServiceError("请求太频繁，请稍后再试", 429)
            pending = [
                t
                for t in self._transfers.values()
                if t.direction == "in" and t.peer_id == sender_id and t.status == "pending"
            ]
            if len(pending) >= MAX_PENDING_OFFERS:
                raise ServiceError("对方还有未处理的接收请求", 429)
            files = self._validate_file_payload(payload.get("files"))
            message = clamp_text(payload.get("message"), MAX_MESSAGE)
            transfer = Transfer(
                id="in_" + secrets.token_hex(6),
                direction="in",
                peer_id=sender_id,
                peer_name=clean_device_name(sender.get("name"), "附近设备"),
                peer_platform=str(sender.get("platform", ""))[:20],
                peer_address=remote_ip,
                files=files,
                message=message,
                status="pending",
                expires_at=now + OFFER_TTL,
                remote_token=secrets.token_urlsafe(24),
            )
            times.append(now)
            self._transfers[transfer.id] = transfer
            result = {
                "id": transfer.id,
                "token": transfer.remote_token,
                "status": transfer.status,
                "expires_at": transfer.expires_at,
            }
        if self._incoming_alert is not None:
            try:
                self._incoming_alert(transfer)
            except Exception:
                log.exception("Incoming desktop alert failed")
        return result

    def incoming_status(self, transfer_id: str, token: str) -> Dict[str, Any]:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or transfer.direction != "in":
                raise ServiceError("接收请求不存在", 404)
            if not token or not secrets.compare_digest(token, transfer.remote_token):
                raise AuthError("无权查看这个接收请求", 403)
            return {
                "id": transfer.id,
                "status": transfer.status,
                "progress": transfer.progress,
                "transferred": transfer.transferred,
                "total_size": transfer.total_size,
                "error": transfer.error,
            }

    def accept_incoming(self, transfer_id: str) -> Dict[str, Any]:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or transfer.direction != "in":
                raise ServiceError("接收请求不存在", 404)
            if transfer.status != "pending":
                raise ServiceError("这个请求已经处理过了", 409)
            if transfer.expires_at and _now() > transfer.expires_at:
                transfer.status = "expired"
                transfer.error = "接收请求已超时"
                transfer.updated_at = _now()
                self._archive_locked(transfer)
                raise ServiceError("接收请求已超时，请让对方重新发送", 409)
            total = sum(item.size for item in transfer.files)
            try:
                free = shutil.disk_usage(self.download_dir).free
            except OSError:
                free = total
            if free < total + 64 * 1024 * 1024:
                raise ServiceError("接收文件夹所在磁盘空间不足", 507)
            try:
                self.download_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise ServiceError(f"无法创建接收文件夹：{exc}") from exc
            base = self.download_dir
            used_paths = set()
            # Other accepted transfers have reserved paths but not necessarily
            # files on disk yet, so include them in the duplicate check.
            for other in self._transfers.values():
                if other.id == transfer.id or other.direction != "in":
                    continue
                if other.status not in {"accepted", "receiving"}:
                    continue
                for entry in other.files:
                    if entry.dest_path:
                        used_paths.add(str(Path(entry.dest_path)).casefold())
            for item in transfer.files:
                relative = safe_relative_path(item.relative_path or item.name, item.name)
                destination = unique_path(base, relative)
                # Never overwrite an existing file. Same-transfer/same-batch
                # duplicates get "name (1).ext" just like existing files.
                suffix_number = 1
                while str(destination).casefold() in used_paths:
                    suffixes = "".join(destination.suffixes)
                    stem = destination.name[: -len(suffixes)] if suffixes else destination.name
                    destination = destination.with_name(f"{stem} ({suffix_number}){suffixes}")
                    suffix_number += 1
                used_paths.add(str(destination).casefold())
                try:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    raise ServiceError(f"无法创建接收目录：{exc}") from exc
                item.dest_path = str(destination)
            transfer.save_dir = str(base)
            transfer.status = "accepted"
            transfer.accepted_at = _now()
            transfer.expires_at = _now() + RECEIVE_TTL
            transfer.updated_at = _now()
            return transfer.public()

    def decline_incoming(self, transfer_id: str) -> Dict[str, Any]:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or transfer.direction != "in":
                raise ServiceError("接收请求不存在", 404)
            if transfer.status != "pending":
                raise ServiceError("这个请求已经处理过了", 409)
            self._finish_transfer_locked(transfer, "declined", "已拒绝接收")
            return transfer.public()

    def begin_incoming_upload(
        self, transfer_id: str, index: int, token: str, content_length: int
    ) -> Tuple[TransferFile, Path]:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or transfer.direction != "in":
                raise ServiceError("接收请求不存在", 404)
            if not token or not secrets.compare_digest(token, transfer.remote_token):
                raise AuthError("无权上传到这个请求", 403)
            if transfer.status not in {"accepted", "receiving"}:
                raise ServiceError("接收请求当前不可写入", 409)
            if index < 0 or index >= len(transfer.files):
                raise ServiceError("文件序号不正确", 404)
            item = transfer.files[index]
            if item.status == "done":
                raise ServiceError("文件已接收完成", 409)
            if content_length != item.size:
                raise ServiceError("文件大小与发送清单不一致", 400)
            if transfer.uploading_index is not None:
                raise ServiceError("另一个文件正在接收", 409)
            if not item.dest_path:
                raise ServiceError("接收路径尚未准备好", 409)
            dest = Path(item.dest_path)
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise ServiceError(f"无法创建目录：{exc}") from exc
            transfer.status = "receiving"
            transfer.uploading_index = index
            item.status = "receiving"
            item.received = 0
            item.error = ""
            transfer.updated_at = _now()
            return item, dest

    def update_incoming_progress(self, transfer_id: str, index: int, received: int) -> None:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or index >= len(transfer.files):
                return
            if transfer.status not in {"accepted", "receiving"}:
                return
            item = transfer.files[index]
            item.received = max(0, min(int(received), item.size))
            transfer.updated_at = _now()

    def finish_incoming_file(self, transfer_id: str, index: int, part_path: Path) -> Tuple[Dict[str, Any], bool]:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or index >= len(transfer.files):
                raise ServiceError("接收请求不存在", 404)
            if transfer.status not in {"accepted", "receiving"}:
                try:
                    part_path.unlink()
                except OSError:
                    pass
                raise ServiceError("接收已经停止", 409)
            item = transfer.files[index]
            if not item.dest_path:
                raise ServiceError("接收路径不存在", 409)
            dest = Path(item.dest_path)
            try:
                actual = part_path.stat().st_size
            except OSError as exc:
                raise ServiceError(f"接收文件写入失败：{exc}") from exc
            if actual != item.size:
                try:
                    part_path.unlink()
                except OSError:
                    pass
                item.status = "failed"
                item.error = "文件大小不完整"
                transfer.status = "failed"
                transfer.error = "文件没有完整接收，请让对方重新发送"
                transfer.uploading_index = None
                transfer.updated_at = _now()
                self._archive_locked(transfer)
                raise ServiceError("文件没有完整接收", 400)
            try:
                os.replace(part_path, dest)
            except OSError as exc:
                raise ServiceError(f"无法保存文件：{exc}") from exc
            item.status = "done"
            item.received = item.size
            transfer.uploading_index = None
            transfer.updated_at = _now()
            all_done = all(entry.status == "done" for entry in transfer.files)
            if all_done:
                self._finish_transfer_locked(transfer, "completed", "")
            else:
                transfer.status = "receiving"
            return transfer.public(), all_done

    def fail_incoming_upload(self, transfer_id: str, index: int, message: str) -> None:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or transfer.status in {"completed", "canceled", "declined", "expired"}:
                return
            item = transfer.files[index] if 0 <= index < len(transfer.files) else None
            if item and item.status != "done":
                item.status = "failed"
                item.error = message
            transfer.uploading_index = None
            transfer.status = "failed"
            transfer.error = message
            transfer.updated_at = _now()
            self._archive_locked(transfer)

    def complete_incoming(self, transfer_id: str, token: str, remote_address: str = "") -> Dict[str, Any]:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or transfer.direction != "in":
                raise ServiceError("接收请求不存在", 404)
            if not token or not secrets.compare_digest(token, transfer.remote_token):
                raise AuthError("无权操作这个请求", 403)
            if transfer.status == "completed":
                return {"status": "completed"}
            if not all(item.status == "done" for item in transfer.files):
                raise ServiceError("还有文件没有接收完成", 409)
            self._finish_transfer_locked(transfer, "completed", "")
            return {"status": "completed"}

    def _cleanup_incoming_files_locked(self, transfer: Transfer) -> None:
        """Remove only files reserved by this transfer, never the receive root."""
        try:
            base = self.download_dir.resolve()
        except OSError:
            return
        for item in transfer.files:
            if not item.dest_path:
                continue
            destination = Path(item.dest_path)
            try:
                resolved = destination.resolve()
                if resolved != base and base not in resolved.parents:
                    continue
            except OSError:
                continue
            for candidate in (
                destination,
                destination.with_name(f".{destination.name}.airshare-part"),
            ):
                try:
                    candidate.unlink()
                except OSError:
                    pass

    def cancel_incoming(self, transfer_id: str) -> Dict[str, Any]:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or transfer.direction != "in":
                raise ServiceError("接收请求不存在", 404)
            if transfer.status in {"completed", "declined", "canceled", "expired", "failed"}:
                return transfer.public()
            self._finish_transfer_locked(transfer, "canceled", "已停止接收")
            self._cleanup_incomplete_incoming_files_locked(transfer)
            return transfer.public()

    def _cleanup_incomplete_incoming_files_locked(self, transfer: Transfer) -> None:
        """Drop only unfinished files; already-received files stay on disk."""
        try:
            base = self.download_dir.resolve()
        except OSError:
            return
        for item in transfer.files:
            if item.status == "done" or not item.dest_path:
                continue
            destination = Path(item.dest_path)
            try:
                resolved = destination.resolve()
                if resolved != base and base not in resolved.parents:
                    continue
            except OSError:
                continue
            for candidate in (
                destination,
                destination.with_name(f".{destination.name}.airshare-part"),
            ):
                try:
                    candidate.unlink()
                except OSError:
                    pass

    def cancel_remote_offer(self, transfer_id: str, token: str) -> Dict[str, Any]:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or transfer.direction != "in":
                raise ServiceError("接收请求不存在", 404)
            if not token or not secrets.compare_digest(token, transfer.remote_token):
                raise AuthError("无权操作这个请求", 403)
            if transfer.status in {"completed", "declined", "canceled", "expired"}:
                return {"status": transfer.status}
            self._cleanup_incoming_files_locked(transfer)
            self._finish_transfer_locked(transfer, "canceled", "发送方取消了传输")
            return {"status": "canceled"}

    # ------------------------------------------------------------------ file serving / reveal
    def file_for_download(self, transfer_id: str, index: int) -> Path:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or transfer.direction != "in":
                raise ServiceError("文件不存在", 404)
            if transfer.status != "completed":
                raise ServiceError("传输还没有完成", 409)
            if index < 0 or index >= len(transfer.files):
                raise ServiceError("文件不存在", 404)
            item = transfer.files[index]
            if item.status != "done" or not item.dest_path:
                raise ServiceError("文件不存在", 404)
            path = Path(item.dest_path)
            try:
                resolved = path.resolve(strict=True)
            except OSError:
                raise ServiceError("文件已被移动或删除", 404) from None
            base = Path(transfer.save_dir).resolve()
            if base not in resolved.parents and resolved != base:
                raise ServiceError("文件路径无效", 403)
            return resolved

    def zip_for_download(self, transfer_id: str) -> Tuple[Path, str]:
        """Create a zip of a completed incoming transfer.

        The archive is materialised in the OS temp directory so the HTTP layer
        can send a normal Content-Length response. Large transfers are capped to
        avoid filling the disk; individual file downloads always remain available.
        """
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer or transfer.direction != "in":
                raise ServiceError("传输不存在", 404)
            if transfer.status != "completed":
                raise ServiceError("传输还没有完成", 409)
            save_dir = Path(transfer.save_dir)
            folder_name = save_dir.name or "AirShare 文件"
            files = [(item, Path(item.dest_path)) for item in transfer.files if item.dest_path]
            total = transfer.total_size
        if not files:
            raise ServiceError("没有可下载的文件", 404)
        if total > 4 * 1024 * 1024 * 1024:
            raise ServiceError("文件太大，无法一次打包下载，请逐个下载", 413)
        try:
            resolved_base = save_dir.resolve(strict=True)
            free = shutil.disk_usage(tempfile.gettempdir()).free
        except OSError as exc:
            raise ServiceError(f"接收文件夹不可用：{exc}") from exc
        if free < total + 32 * 1024 * 1024:
            raise ServiceError("临时空间不足，请逐个下载文件", 507)
        handle = tempfile.NamedTemporaryFile(
            prefix=f"airshare-{transfer.id}-", suffix=".zip", delete=False
        )
        archive_path = Path(handle.name)
        handle.close()
        try:
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
                for item, path in files:
                    try:
                        resolved = path.resolve(strict=True)
                        relative = resolved.relative_to(resolved_base)
                    except (OSError, ValueError):
                        raise ServiceError(f"文件已被移动或删除：{item.name}", 404) from None
                    arcname = PurePosixPath(folder_name).joinpath(PurePosixPath(*relative.parts))
                    archive.write(resolved, arcname=str(arcname))
            return archive_path, f"{clean_file_name(folder_name, 'AirShare 文件')}.zip"
        except Exception:
            try:
                archive_path.unlink()
            except OSError:
                pass
            raise

    def reveal_transfer(self, transfer_id: str) -> None:
        if self.managed_service:
            raise ServiceError("后台服务模式下请从托盘菜单打开接收文件夹", 409)
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            save_dir = transfer.save_dir if transfer else ""
            history_entry = next(
                (item for item in self._history if item.get("id") == transfer_id), None
            )
        if not save_dir and history_entry:
            save_dir = str(history_entry.get("save_dir", ""))
        for candidate in (save_dir, str(self.download_dir)):
            if candidate and Path(candidate).exists():
                open_in_file_manager(Path(candidate))
                return
        raise ServiceError("文件夹不存在", 404)

    def open_download_folder(self) -> None:
        if self.managed_service:
            raise ServiceError("后台服务模式下请从托盘菜单打开接收文件夹", 409)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        open_in_file_manager(self.download_dir)

    def get_transfer(self, transfer_id: str) -> Optional[Transfer]:
        with self._lock:
            return self._transfers.get(transfer_id)

    # ------------------------------------------------------------------ state helpers
    def _peer_json(
        self,
        address: str,
        port: int,
        method: str,
        path: str,
        payload: Any = None,
        *,
        token: str = "",
        timeout: float = 8.0,
    ) -> Dict[str, Any]:
        if not address or not port:
            raise OSError("设备地址不可用")
        body = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        conn = http.client.HTTPConnection(address, port, timeout=timeout)
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            data = response.read(MAX_OFFER_BYTES)
            if response.status >= 400:
                try:
                    parsed = json.loads(data.decode("utf-8"))
                    message = str(parsed.get("error", ""))
                except Exception:
                    message = ""
                raise OSError(message or f"HTTP {response.status}")
            if not data:
                return {}
            parsed = json.loads(data.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise OSError("响应格式不正确")
            return parsed
        finally:
            conn.close()

    def _friendly_network_error(self, exc: Exception) -> str:
        text = str(exc)
        if isinstance(exc, TimeoutError) or "timed out" in text:
            return "连接超时"
        if "refused" in text or "Connection refused" in text:
            return "对方程序没有在监听"
        return text[:120] or "网络不可达"

    def _finish_transfer(self, transfer_id: str, status: str, message: str = "") -> None:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer:
                return
            self._finish_transfer_locked(transfer, status, message)

    def _finish_transfer_locked(self, transfer: Transfer, status: str, message: str = "") -> None:
        transfer.status = status
        transfer.updated_at = _now()
        transfer.uploading_index = None
        if status == "completed":
            transfer.completed_at = _now()
            transfer.error = ""
        elif message:
            transfer.error = message
        if status in {"declined", "canceled"}:
            for item in transfer.files:
                if item.status not in {"done"}:
                    item.status = "canceled" if status == "canceled" else "declined"
        self._archive_locked(transfer)

    def _fail_transfer(self, transfer_id: str, message: str) -> None:
        self._finish_transfer(transfer_id, "failed", message)

    def _archive_locked(self, transfer: Transfer) -> None:
        snapshot = transfer.archive()
        for index, item in enumerate(self._history):
            if item.get("id") == transfer.id:
                # A failed send can be retried; its durable record must follow the
                # transfer to the final state rather than freeze on the first error.
                self._history[index] = snapshot
                self._persist_history_locked()
                return
        self._history.insert(0, snapshot)
        del self._history[HISTORY_LIMIT:]
        self._persist_history_locked()

    def _persist_history_locked(self) -> None:
        import tempfile

        path = self.prefs.home / "history.json"
        try:
            fd, tmp = tempfile.mkstemp(prefix=".history-", dir=str(self.prefs.home))
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._history, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            os.replace(tmp, path)
        except OSError:
            log.exception("Could not persist transfer history")

    def _load_history(self) -> None:
        path = self.prefs.home / "history.json"
        try:
            with path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, list):
                self._history = [item for item in data if isinstance(item, dict)][:HISTORY_LIMIT]
        except (OSError, ValueError):
            self._history = []

    def _sweep_loop(self) -> None:
        while not self._stop.wait(3.0):
            now = _now()
            changed = []
            with self._lock:
                for transfer in list(self._transfers.values()):
                    if transfer.status == "pending" and transfer.expires_at and now > transfer.expires_at:
                        transfer.status = "expired"
                        transfer.error = "接收确认已超时"
                        transfer.updated_at = now
                        self._archive_locked(transfer)
                        changed.append(transfer.id)
                    elif (
                        transfer.direction == "in"
                        and transfer.status == "accepted"
                        and transfer.accepted_at
                        and now - transfer.accepted_at > RECEIVE_START_TIMEOUT
                    ):
                        transfer.status = "failed"
                        transfer.error = "对方在 1 分钟内没有开始发送，接收已停止"
                        transfer.uploading_index = None
                        transfer.updated_at = now
                        self._archive_locked(transfer)
                        changed.append(transfer.id)
                    elif (
                        transfer.direction == "in"
                        and transfer.status == "receiving"
                        and now - transfer.updated_at > TRANSFER_IDLE_TIMEOUT
                    ):
                        transfer.status = "failed"
                        transfer.error = "传输长时间没有进展，已停止"
                        transfer.uploading_index = None
                        transfer.updated_at = now
                        self._archive_locked(transfer)
                        changed.append(transfer.id)
                    elif (
                        transfer.direction == "out"
                        and transfer.status == "accepted"
                        and transfer.accepted_at
                        and now - transfer.accepted_at > RECEIVE_START_TIMEOUT
                    ):
                        transfer.status = "failed"
                        transfer.error = "确认接收后没有开始发送，传输已停止"
                        transfer.updated_at = now
                        self._archive_locked(transfer)
                        changed.append(transfer.id)
                    elif (
                        transfer.direction == "out"
                        and transfer.status == "uploading"
                        and now - transfer.updated_at > TRANSFER_IDLE_TIMEOUT
                    ):
                        transfer.status = "failed"
                        transfer.error = "传输长时间没有进展，已停止"
                        transfer.uploading_index = None
                        transfer.updated_at = now
                        self._archive_locked(transfer)
                        changed.append(transfer.id)
                    elif (
                        transfer.status in {"accepted", "receiving"}
                        and transfer.expires_at
                        and now > transfer.expires_at
                    ):
                        transfer.status = "failed"
                        transfer.error = "接收超时，传输已中止"
                        transfer.uploading_index = None
                        transfer.updated_at = now
                        self._archive_locked(transfer)
                        changed.append(transfer.id)
                # Keep finished in-memory records bounded; history keeps the durable copy.
                if len(self._transfers) > HISTORY_LIMIT * 2:
                    removable = sorted(
                        (t for t in self._transfers.values() if t.is_finished),
                        key=lambda t: t.updated_at,
                    )
                    for transfer in removable[: len(self._transfers) - HISTORY_LIMIT]:
                        self._transfers.pop(transfer.id, None)
            if changed:
                log.debug("Expired transfers: %s", ", ".join(changed))
