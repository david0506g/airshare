"""Command-line entry point for AirShare."""

from __future__ import annotations

import argparse
import json
import logging
import os
import platform
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from . import __version__
from .config import (
    DEFAULT_DISCOVERY_PORT,
    DEFAULT_HTTP_PORT,
    Preferences,
    state_home,
)
from .core import AirShareCore
from .util import clean_device_name, local_ipv4_addresses


class InstanceLock:
    """Prevent two AirShare instances from sharing one identity and data folder."""

    def __init__(self, home: Path):
        self.home = home
        self.path = home / ".instance.lock"
        self.runtime_path = home / "runtime.json"
        self.fd: int | None = None

    def acquire(self) -> bool:
        self.home.mkdir(parents=True, exist_ok=True)
        self.fd = os.open(str(self.path), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            # Some Windows versions refuse to lock a zero-length region.
            if os.fstat(self.fd).st_size == 0:
                os.write(self.fd, b"0")
            os.lseek(self.fd, 0, os.SEEK_SET)
            if os.name == "nt":
                import msvcrt

                os.lseek(self.fd, 0, os.SEEK_SET)
                msvcrt.locking(self.fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            os.close(self.fd)
            self.fd = None
            return False

    def write_runtime(self, port: int) -> None:
        temp = self.home / ".runtime.tmp"
        try:
            with temp.open("w", encoding="utf-8") as fh:
                json.dump({"port": port, "pid": os.getpid()}, fh)
                fh.write("\n")
            os.replace(temp, self.runtime_path)
        except OSError:
            pass

    def existing_url(self) -> str | None:
        for _ in range(12):
            try:
                with self.runtime_path.open("r", encoding="utf-8") as fh:
                    data = json.load(fh)
                port = int(data.get("port", 0))
                if 0 < port < 65536:
                    return f"http://127.0.0.1:{port}/"
            except (OSError, ValueError, TypeError):
                pass
            time.sleep(0.15)
        return None

    def release(self) -> None:
        try:
            self.runtime_path.unlink()
        except OSError:
            pass
        if self.fd is not None:
            try:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(self.fd, 0, os.SEEK_SET)
                    msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(self.fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None


def setup_logging(home: Path, verbose: bool = False) -> None:
    home.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    for handler in list(root.handlers):
        root.removeHandler(handler)
    file_handler = RotatingFileHandler(
        home / "airshare.log", maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8"
    )
    file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    file_handler.setLevel(logging.DEBUG)
    root.addHandler(file_handler)
    stream = logging.StreamHandler()
    stream.setFormatter(logging.Formatter("%(message)s"))
    stream.setLevel(logging.DEBUG if verbose else logging.INFO)
    root.addHandler(stream)
    # Silence chatty per-request access logs unless explicitly debugging.
    logging.getLogger("airshare.http").setLevel(logging.INFO if verbose else logging.WARNING)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="airshare",
        description="AirShare — 在局域网内快速、安心地传文件。",
    )
    parser.add_argument("--name", help="本机在其他设备上显示的名称")
    parser.add_argument("--port", type=int, default=DEFAULT_HTTP_PORT, help="本地服务端口（默认 47824，0 表示自动）")
    parser.add_argument(
        "--discovery-port",
        type=int,
        default=DEFAULT_DISCOVERY_PORT,
        help="设备发现 UDP 端口（默认 47823）",
    )
    parser.add_argument("--downloads", help="接收文件保存目录（默认 ~/Downloads/AirShare）")
    parser.add_argument("--home", help="配置与历史目录（默认 ~/.airshare）")
    parser.add_argument("--access-code", help="固定 6 位访问码（默认每次启动随机生成）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument(
        "--parent-pid",
        type=int,
        default=None,
        help="桌面外壳的进程 ID；外壳退出时本进程自动退出（内部使用）",
    )
    parser.add_argument(
        "--service-mode",
        action="store_true",
        help="由系统服务托管：隐藏本机文件管理器相关按钮（内部使用）",
    )
    parser.add_argument(
        "--notify-desktop",
        action="store_true",
        help="收到新的接收请求时激活本机 AirShare 窗口（macOS 内部使用）",
    )
    parser.add_argument("--verbose", action="store_true", help="输出详细日志")
    parser.add_argument("--version", action="version", version=f"AirShare {__version__}")
    return parser


def _process_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            synchronize = 0x00100000
            wait_timeout = 0x00000102
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            kernel32.WaitForSingleObject.restype = wintypes.DWORD
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.restype = wintypes.BOOL
            handle = kernel32.OpenProcess(synchronize, False, pid)
            if not handle:
                return False
            try:
                return kernel32.WaitForSingleObject(handle, 0) == wait_timeout
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _watch_parent(pid: int) -> None:
    while True:
        time.sleep(2.0)
        if not _process_is_alive(pid):
            logging.getLogger("airshare").info("Desktop parent process exited; stopping backend")
            os._exit(0)


def _notify_desktop_app(transfer: Any) -> None:
    if platform.system() != "Darwin":
        return
    # The launchd service can receive a file while the menu-bar app is closed.
    # Reopen/activate the app so the existing web UI can show its confirmation
    # sheet. open(1) is part of macOS and works from the user's Aqua session.
    try:
        subprocess.Popen(
            ["/usr/bin/open", "-b", "com.airshare.app"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    except OSError:
        logging.getLogger("airshare").exception("Could not activate AirShare for an incoming request")


def _print_banner(core: AirShareCore) -> None:
    line = "─" * 58
    print("")
    print(line)
    print("  AirShare  ·  把文件，轻轻送过去")
    print(line)
    print(f"  本机名称   {core.name}  ({core.platform})")
    print(f"  本机访问   {core.local_url}")
    if local_ipv4_addresses():
        for item in core.lan_urls():
            print(f"  手机加入   {item['join_url']}")
        print(f"  访问码     {core.access_code}")
    else:
        print("  未检测到局域网地址，请先连接 Wi-Fi / 热点 / 蓝牙个人热点")
    print(f"  接收目录   {core.download_dir}")
    print(line)
    print("  保持此窗口开启。按 Ctrl+C 退出。")
    print("")


def main(argv=None) -> int:
    # pythonw.exe on Windows sets stdio to None. launchd also redirects stdio
    # to files, but keeping this guard makes service mode safe on both systems.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.home:
        os.environ["AIRSHARE_HOME"] = str(Path(args.home).expanduser().resolve())
    lock = None
    core = None
    try:
        home = state_home()
        setup_logging(home, args.verbose)
        lock = InstanceLock(home)
        if not lock.acquire():
            existing = lock.existing_url()
            if existing:
                print(f"AirShare 已经在运行：{existing}")
                if not args.no_browser:
                    try:
                        webbrowser.open(existing)
                    except Exception:
                        pass
                return 0
            print("AirShare 已经在运行，请使用已打开的窗口。", file=sys.stderr)
            return 0
        prefs = Preferences(
            home,
            Path(args.downloads).expanduser() if args.downloads else None,
        )
        name = clean_device_name(args.name, prefs.name) if args.name else prefs.name
        if name != prefs.name:
            prefs.name = name
        download_dir = Path(args.downloads).expanduser() if args.downloads else prefs.download_dir
        core = AirShareCore(
            preferences=prefs,
            download_dir=download_dir,
            discovery_port=args.discovery_port,
            http_port=args.port,
            access_code=args.access_code or os.environ.get("AIRSHARE_CODE", ""),
            auto_open_browser=not args.no_browser,
            managed_service=args.service_mode,
            incoming_alert=_notify_desktop_app if args.notify_desktop else None,
        )
        core.start()
        lock.write_runtime(core.http_port)
        if args.parent_pid:
            threading.Thread(
                target=_watch_parent,
                args=(args.parent_pid,),
                name="airshare-parent-watch",
                daemon=True,
            ).start()
        _print_banner(core)
    except OSError as exc:
        print(f"启动失败：{exc}", file=sys.stderr)
        print("提示：检查端口是否被占用，或以 --port 0 自动选择端口。", file=sys.stderr)
        if core is not None:
            try:
                core.stop()
            except Exception:
                pass
        if lock:
            lock.release()
        return 1
    except ValueError as exc:
        print(f"启动失败：{exc}", file=sys.stderr)
        if core is not None:
            try:
                core.stop()
            except Exception:
                pass
        if lock:
            lock.release()
        return 1

    stopping = []

    def stop(_signum=None, _frame=None):
        if stopping:
            return
        stopping.append(True)
        print("\n正在停止 AirShare…")
        core.stop()

    for signame in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, signame, None)
        if sig is not None:
            try:
                signal.signal(sig, stop)
            except (OSError, ValueError):
                pass
    try:
        while not stopping:
            time.sleep(0.5)
    except KeyboardInterrupt:
        stop()
    finally:
        if core is not None and not stopping:
            try:
                core.stop()
            except Exception:
                pass
        if lock is not None:
            lock.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
