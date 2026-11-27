"""General helpers shared by the server, discovery and UI."""

from __future__ import annotations

import errno
import ipaddress
import json
import os
import platform
import re
import socket
import struct
import subprocess
import sys
import unicodedata
from pathlib import Path, PurePosixPath
from typing import Any, List, Tuple

_WINDOWS_RESERVED = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
_INVALID_CHARS = re.compile(r'[\x00-\x1f<>:"/\\|?*]')


def clamp_text(value: Any, maximum: int, fallback: str = "") -> str:
    if value is None:
        return fallback
    text = str(value)
    text = "".join(ch for ch in text if ch >= " " and ch != "\x7f").strip()
    return text[:maximum] if text else fallback


def clean_device_name(value: Any, fallback: str = "未命名设备") -> str:
    return clamp_text(value, 40, fallback)


def clean_file_name(value: Any, fallback: str = "未命名文件") -> str:
    name = str(value or "")
    name = name.replace("\\", "/").split("/")[-1]
    name = unicodedata.normalize("NFC", name)
    name = _INVALID_CHARS.sub("_", name).strip().strip(".")
    if not name:
        name = fallback
    if name.lower().split(".")[0] in _WINDOWS_RESERVED:
        name = "_" + name
    if len(name) > 180:
        stem, dot, ext = name.rpartition(".")
        if dot and len(ext) <= 16:
            name = stem[: 180 - len(ext) - 1] + "." + ext
        else:
            name = name[:180]
    return name


def safe_relative_path(value: Any, fallback_name: str) -> PurePosixPath:
    """Return a safe relative path that can never escape its transfer folder."""
    raw = str(value or "").replace("\\", "/")
    raw = unicodedata.normalize("NFC", raw)
    parts: List[str] = []
    for part in raw.split("/"):
        if part in ("", ".", "..") or part.startswith("."):
            continue
        clean = clean_file_name(part)
        if clean:
            parts.append(clean)
    if not parts:
        parts = [clean_file_name(fallback_name)]
    # Keep directory trees useful but bounded for long Windows paths too.
    if len(parts) > 16:
        parts = parts[:15] + [parts[-1]]
    relative = PurePosixPath(*parts)
    if len(str(relative)) > 170 and len(parts) > 1:
        filename = parts[-1]
        kept: List[str] = []
        used = len(filename)
        for directory in reversed(parts[:-1]):
            if used + len(directory) + 1 > 155:
                break
            kept.insert(0, directory)
            used += len(directory) + 1
        parts = kept + [filename]
    return PurePosixPath(*parts)


def unique_path(base: Path, relative: PurePosixPath) -> Path:
    """Find an unused path while preserving the extension."""
    candidate = base.joinpath(*relative.parts)
    if not candidate.exists():
        return candidate
    parent = candidate.parent
    for index in range(1, 1000):
        suffix = "".join(candidate.suffixes)
        stem = candidate.name[: -len(suffix)] if suffix else candidate.name
        next_candidate = parent / f"{stem} ({index}){suffix}"
        if not next_candidate.exists():
            return next_candidate
    raise OSError("无法为文件生成不重复的名称")


def human_size(size: Any) -> str:
    try:
        value = float(size)
    except (TypeError, ValueError):
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    unit = 0
    while value >= 1024 and unit < len(units) - 1:
        value /= 1024
        unit += 1
    if unit == 0:
        return f"{int(value)} B"
    if value >= 100:
        return f"{value:.0f} {units[unit]}"
    if value >= 10:
        return f"{value:.1f} {units[unit]}"
    return f"{value:.2f} {units[unit]}"


def _unix_interface_addresses() -> List[str]:
    """Enumerate every IPv4 interface on macOS/Linux.

    ``getaddrinfo(hostname)`` only reports the default-facing address on many
    machines. AirShare also needs to discover peers over secondary links such as
    a Bluetooth PAN, so enumerate interfaces when the platform supports it.
    """
    found: List[str] = []
    if os.name == "nt":
        return found
    try:
        import fcntl  # noqa: PLC0415

        request = 0xC0206921 if platform.system() == "Darwin" else 0x8915  # SIOCGIFADDR
        for _, name in socket.if_nameindex():
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                result = fcntl.ioctl(
                    sock.fileno(),
                    request,
                    struct.pack("256s", name.encode("utf-8")[:15]),
                )
                found.append(socket.inet_ntoa(result[20:24]))
            except OSError:
                continue
            finally:
                sock.close()
    except (ImportError, OSError):
        pass
    return found


def local_ipv4_addresses() -> List[str]:
    addresses = set()
    # The UDP-connect trick finds the interface used for the default route.
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        addresses.add(sock.getsockname()[0])
    except OSError:
        pass
    finally:
        sock.close()
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = item[4][0]
            if address:
                addresses.add(address)
        addresses.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    addresses.update(_unix_interface_addresses())
    result = []
    for raw in addresses:
        try:
            ip = ipaddress.IPv4Address(raw)
        except ValueError:
            continue
        if ip.is_loopback or ip.is_link_local or ip.is_multicast:
            continue
        result.append(str(ip))
    # Prefer private LAN addresses, then a stable sort for a calm UI.
    result.sort(key=lambda a: (not ipaddress.IPv4Address(a).is_private, a))
    return result


def best_lan_ip() -> str | None:
    addresses = local_ipv4_addresses()
    return addresses[0] if addresses else None


def interface_networks() -> List[Tuple[str, str]]:
    """Return (address, broadcast) pairs using only the standard library.

    The primary route plus hostname resolution is enough for the common
    Wi-Fi / hotspot / Bluetooth-PAN cases. Errors are intentionally ignored.
    """
    networks: List[Tuple[str, str]] = []
    for address in local_ipv4_addresses():
        try:
            parts = address.split(".")
            broadcast = ".".join(parts[:3] + ["255"])
        except Exception:
            broadcast = "255.255.255.255"
        networks.append((address, broadcast))
    return networks


def open_in_file_manager(path: Path) -> None:
    target = str(path)
    if sys.platform == "darwin":
        subprocess.Popen(["open", target], close_fds=True)
    elif os.name == "nt":
        os.startfile(target)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", target], close_fds=True)


def best_effort_unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError as exc:
        if exc.errno not in (errno.ENOENT, errno.EACCES, errno.EPERM):
            raise


def json_dumps(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def format_platform(platform_name: str) -> str:
    return {
        "Darwin": "macOS",
        "Windows": "Windows",
        "Linux": "Linux",
        "Android": "Android",
        "iOS": "iOS",
    }.get(platform_name, platform_name)


def ip_tuple(address: str) -> str:
    try:
        return str(ipaddress.ip_address(address))
    except ValueError:
        return address
