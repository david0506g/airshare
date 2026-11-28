"""Runtime configuration and small persistent preferences."""

from __future__ import annotations

import json
import os
import platform
import socket
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict

APP_NAME = "AirShare"
VERSION = "0.2.0"
PROTOCOL_VERSION = 1

DEFAULT_DISCOVERY_PORT = 47823
DISCOVERY_GROUP = "239.255.77.77"
ANNOUNCE_INTERVAL = 3.0
PEER_TTL = 12.0
OFFER_TTL = 300.0
RECEIVE_TTL = 60 * 60
RECEIVE_START_TIMEOUT = 60.0
TRANSFER_IDLE_TIMEOUT = 120.0
MAX_FILES = 500
MAX_OFFER_BYTES = 8 * 1024 * 1024
MAX_JSON_BODY = 1024 * 1024
DEFAULT_HTTP_PORT = 47824


def default_device_name() -> str:
    system = platform.system()
    host = socket.gethostname().split(".")[0].strip()
    if system == "Darwin":
        # macOS keeps a separate, human-friendly Computer Name. It is often
        # "穆阳的MacBook Pro" even when the Unix hostname is a slug.
        try:
            result = subprocess.run(
                ["scutil", "--get", "ComputerName"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            computer_name = result.stdout.strip()
            if computer_name:
                host = computer_name
        except (OSError, subprocess.SubprocessError):
            pass
    if not host:
        host = "AirShare"
    return host


def platform_label() -> str:
    system = platform.system()
    if system == "Darwin":
        return "macOS"
    if system == "Windows":
        return "Windows"
    if system == "Linux":
        return "Linux"
    return system or "Unknown"


def state_home() -> Path:
    override = os.environ.get("AIRSHARE_HOME")
    if override:
        return Path(override).expanduser().resolve()
    return Path.home() / ".airshare"


def default_download_dir() -> Path:
    override = os.environ.get("AIRSHARE_DOWNLOADS")
    if override:
        return Path(override).expanduser().resolve()
    return Path.home() / "Downloads" / APP_NAME


class Preferences:
    """A tiny atomic JSON preference store.

    Only non-sensitive preferences live here. The LAN access code is deliberately
    generated afresh for each launch.
    """

    def __init__(self, home: Path, download_dir: Path | None = None):
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.path = self.home / "settings.json"
        self._data: Dict[str, Any] = {}
        self._load()
        if not self._data.get("device_id"):
            self._data["device_id"] = uuid.uuid4().hex
        if not self._data.get("name"):
            self._data["name"] = default_device_name()
        if download_dir is not None:
            self._data["download_dir"] = str(Path(download_dir).expanduser().resolve())
        if not self._data.get("download_dir"):
            self._data["download_dir"] = str(default_download_dir())
        self.save()

    def _load(self) -> None:
        try:
            with self.path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                self._data = data
        except (OSError, ValueError):
            self._data = {}

    def save(self) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".settings-", dir=str(self.home))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            os.replace(tmp, self.path)
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
        self.save()

    @property
    def device_id(self) -> str:
        return str(self._data["device_id"])

    @property
    def name(self) -> str:
        return str(self._data["name"])

    @name.setter
    def name(self, value: str) -> None:
        self._data["name"] = value
        self.save()

    @property
    def download_dir(self) -> Path:
        path = Path(str(self._data["download_dir"])).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        return path
