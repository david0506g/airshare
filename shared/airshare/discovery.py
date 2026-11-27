"""Zero-configuration peer discovery over UDP multicast and broadcast."""

from __future__ import annotations

import json
import logging
import socket
import struct
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .config import (
    ANNOUNCE_INTERVAL,
    DISCOVERY_GROUP,
    PEER_TTL,
    PROTOCOL_VERSION,
)
from .util import local_ipv4_addresses

log = logging.getLogger("airshare.discovery")


@dataclass
class Peer:
    id: str
    name: str
    platform: str = "Unknown"
    version: str = ""
    address: str = ""
    port: int = 0
    last_seen: float = field(default_factory=time.time)
    manual: bool = False
    manual_address: str = ""

    def is_online(self, now: Optional[float] = None) -> bool:
        if self.manual:
            return True
        return (now or time.time()) - self.last_seen < PEER_TTL

    def public(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "platform": self.platform,
            "version": self.version,
            "address": self.manual_address or self.address,
            "online": self.is_online(),
            "manual": self.manual,
        }


class PeerRegistry:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._peers: Dict[str, Peer] = {}

    def upsert_announced(
        self, *, device_id: str, name: str, platform: str, version: str, address: str, port: int
    ) -> None:
        now = time.time()
        with self._lock:
            peer = self._peers.get(device_id)
            if peer is None:
                peer = Peer(
                    id=device_id,
                    name=name,
                    platform=platform,
                    version=version,
                    address=address,
                    port=port,
                    last_seen=now,
                )
                self._peers[device_id] = peer
            else:
                peer.name = name
                peer.platform = platform
                peer.version = version
                peer.address = address
                peer.port = port
                peer.last_seen = now
                # A saved manual endpoint remains valid even while the peer is
                # also visible through auto-discovery.

    def add_manual(self, *, device_id: str, name: str, platform: str, version: str, address: str, port: int) -> Peer:
        display = address if port in (0, 80) else f"{address}:{port}"
        with self._lock:
            existing = self._peers.get(device_id)
            peer = Peer(
                id=device_id,
                name=name,
                platform=platform,
                version=version,
                address=address,
                port=port,
                last_seen=time.time(),
                manual=True,
                manual_address=display,
            )
            if existing and not existing.manual:
                # Keep the live route that discovery found.
                peer.address = existing.address
                peer.port = existing.port
            self._peers[device_id] = peer
            return peer

    def remove(self, device_id: str) -> None:
        with self._lock:
            peer = self._peers.get(device_id)
            if peer and not peer.manual:
                self._peers.pop(device_id, None)

    def get(self, device_id: str) -> Optional[Peer]:
        with self._lock:
            return self._peers.get(device_id)

    def snapshot(self) -> List[Peer]:
        now = time.time()
        with self._lock:
            peers = list(self._peers.values())
        peers.sort(key=lambda p: (not p.is_online(now), p.name.casefold(), p.id))
        return peers

    def remove_stale(self) -> None:
        with self._lock:
            for device_id, peer in list(self._peers.items()):
                if not peer.manual and time.time() - peer.last_seen >= PEER_TTL:
                    # Keep stale entries out of the list; they will return on the next announce.
                    self._peers.pop(device_id, None)

    def manual_endpoints(self) -> List[str]:
        with self._lock:
            return sorted({p.manual_address for p in self._peers.values() if p.manual and p.manual_address})


class DiscoveryService:
    """Sends presence announcements and collects peers from the LAN.

    Both multicast and subnet broadcast are attempted so the app also works on
    simple Wi-Fi networks, hotspots and OS-provided Bluetooth PAN links where
    multicast may be filtered.
    """

    def __init__(
        self,
        *,
        device_id: str,
        http_port: int,
        info_provider: Callable[[], Dict[str, Any]],
        port: int = 0,
        registry: Optional[PeerRegistry] = None,
        visible_provider: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.device_id = device_id
        self.http_port = http_port
        self.info_provider = info_provider
        self.port = port
        self.registry = registry or PeerRegistry()
        self._visible_provider = visible_provider
        self._stop = threading.Event()
        self._listen_sock: Optional[socket.socket] = None
        self._threads: List[threading.Thread] = []
        self._last_error = ""

    def start(self) -> None:
        self._open_listener()
        self._threads = [
            threading.Thread(target=self._listen_loop, name="airshare-discovery-listen", daemon=True),
            threading.Thread(target=self._announce_loop, name="airshare-discovery-announce", daemon=True),
        ]
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        self._stop.set()
        try:
            self._send_goodbye()
        except Exception:
            pass
        sock = self._listen_sock
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        for thread in self._threads:
            thread.join(timeout=1.5)

    def _is_visible(self) -> bool:
        return self._visible_provider is None or bool(self._visible_provider())

    def announce_now(self) -> None:
        if self._is_visible():
            self._send_announcement()

    def go_offline_now(self) -> None:
        """Tell peers to remove us immediately when entering stealth mode."""
        self._send_goodbye()

    def _open_listener(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        except OSError:
            pass
        try:
            sock.bind(("", self.port))
        except OSError:
            sock.close()
            raise
        sock.settimeout(1.0)
        joined = 0
        for address in local_ipv4_addresses():
            try:
                mreq = struct.pack("4s4s", socket.inet_aton(DISCOVERY_GROUP), socket.inet_aton(address))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
                joined += 1
            except OSError:
                continue
        if joined == 0:
            try:
                mreq = struct.pack("4s4s", socket.inet_aton(DISCOVERY_GROUP), struct.pack("4s", b"\x00" * 4))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            except OSError as exc:
                self._last_error = str(exc)
                log.warning("Multicast join failed: %s", exc)
        self._listen_sock = sock

    def _announce_packet(self) -> bytes:
        info = self.info_provider()
        packet = {
            "v": PROTOCOL_VERSION,
            "type": "announce",
            "id": self.device_id,
            "name": info.get("name", "AirShare"),
            "platform": info.get("platform", ""),
            "version": info.get("version", ""),
            "http": self.http_port,
            "ts": int(time.time()),
        }
        return json.dumps(packet, ensure_ascii=False).encode("utf-8")

    def _send_announcement(self) -> None:
        packet = self._announce_packet()
        addresses = local_ipv4_addresses() or ["0.0.0.0"]
        sent = False
        for address in addresses:
            sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sender.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sender.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
                sender.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
                if address != "0.0.0.0":
                    try:
                        sender.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
                    except OSError:
                        pass
                    try:
                        sender.bind((address, 0))
                    except OSError:
                        pass
                try:
                    sender.sendto(packet, (DISCOVERY_GROUP, self.port))
                    sent = True
                except OSError:
                    pass
                parts = address.split(".")
                if len(parts) == 4 and address != "0.0.0.0":
                    subnet_broadcast = ".".join(parts[:3] + ["255"])
                    for target in (subnet_broadcast, "255.255.255.255"):
                        try:
                            sender.sendto(packet, (target, self.port))
                            sent = True
                        except OSError:
                            pass
            finally:
                sender.close()
        if not sent:
            self._last_error = "无法发送局域网广播，请检查防火墙或手动添加设备"
            log.debug("No discovery packet could be sent")

    def _announce_loop(self) -> None:
        # A short delay keeps app launch snappy while letting the HTTP server bind.
        self._stop.wait(0.35)
        while not self._stop.is_set():
            try:
                if self._is_visible():
                    self._send_announcement()
                self.registry.remove_stale()
            except Exception:
                log.exception("Discovery announcement failed")
                self._last_error = "设备发现广播暂时不可用"
            self._stop.wait(ANNOUNCE_INTERVAL)

    def _listen_loop(self) -> None:
        sock = self._listen_sock
        if sock is None:
            return
        while not self._stop.is_set():
            try:
                data, addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            if len(data) > 16384:
                continue
            self.handle_packet(data, addr[0])

    def handle_packet(self, data: bytes, source: str) -> bool:
        """Validate a discovery datagram. Kept separate so it is easy to test."""
        try:
            packet = json.loads(data.decode("utf-8", "replace"))
        except (ValueError, UnicodeError):
            return False
        if not isinstance(packet, dict) or packet.get("v") != PROTOCOL_VERSION:
            return False
        device_id = str(packet.get("id", ""))[:80]
        if not device_id or device_id == self.device_id:
            return False
        kind = packet.get("type")
        if kind == "bye":
            self.registry.remove(device_id)
            return True
        if kind != "announce":
            return False
        try:
            http_port = int(packet.get("http", 0))
        except (TypeError, ValueError):
            return False
        if not 0 < http_port < 65536 or not source:
            return False
        name = str(packet.get("name", "未命名设备"))[:40] or "未命名设备"
        platform = str(packet.get("platform", ""))[:20]
        version = str(packet.get("version", ""))[:20]
        self.registry.upsert_announced(
            device_id=device_id,
            name=name,
            platform=platform,
            version=version,
            address=source,
            port=http_port,
        )
        return True

    def _send_goodbye(self) -> None:
        packet = json.dumps(
            {"v": PROTOCOL_VERSION, "type": "bye", "id": self.device_id, "ts": int(time.time())},
            ensure_ascii=False,
        ).encode("utf-8")
        for address in local_ipv4_addresses() or ["0.0.0.0"]:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                if address != "0.0.0.0":
                    try:
                        sock.bind((address, 0))
                    except OSError:
                        pass
                sock.sendto(packet, (DISCOVERY_GROUP, self.port))
                if address != "0.0.0.0":
                    parts = address.split(".")
                    if len(parts) == 4:
                        sock.sendto(packet, (".".join(parts[:3] + ["255"]), self.port))
            except OSError:
                pass
            finally:
                sock.close()

    @property
    def last_error(self) -> str:
        return self._last_error
