#!/usr/bin/env python3
"""Linux desktop shell for AirShare.

The backend shares its protocol, HTTP API and web UI with macOS/Windows.
This shell only provides a native GTK window and a systemd-user service.
"""
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gio, GLib, Gtk, WebKit2

APP_ID = "com.airshare.app.Linux"
APP_TITLE = "纸飞机"
BACKEND = "/usr/lib/airshare/airshare-backend"
APP_HOME = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "AirShare"
DOWNLOADS = Path.home() / "Downloads" / "AirShare"
DEFAULT_URL = "http://127.0.0.1:47824/"
LOCAL_DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "airshare"


def backend_alive():
    try:
        urllib.request.urlopen(DEFAULT_URL + "api/public/info", timeout=1).read(64)
        return True
    except Exception:
        return False


def run(*args):
    try:
        return subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15).returncode == 0
    except Exception:
        return False


def ensure_service():
    """Enable the installed systemd user service. Fall back to a child process."""
    if backend_alive():
        return
    if Path("/run/systemd/system").exists() and run("systemctl", "--user", "daemon-reload"):
        run("systemctl", "--user", "enable", "--now", "airshare.service")
    for _ in range(30):
        if backend_alive():
            return
        time.sleep(0.2)
    if not backend_alive() and Path(BACKEND).exists():
        # Useful in a live session without systemd (for example, some containers).
        subprocess.Popen(
            [BACKEND, "--no-browser", "--home", str(APP_HOME), "--downloads", str(DOWNLOADS)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        for _ in range(30):
            if backend_alive():
                return
            time.sleep(0.2)


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=APP_TITLE)
        self.set_default_size(1180, 860)
        self.set_icon_name("airshare")
        self.web = WebKit2.WebView()
        settings = self.web.get_settings()
        settings.set_enable_javascript(True)
        settings.set_enable_local_storage(True)
        settings.set_enable_developer_extras(False)
        self.web.load_uri(DEFAULT_URL + "?app=1")
        self.add(self.web)

        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.set_title(APP_TITLE)
        menu = Gio.Menu()
        menu.append("重新载入", "app.reload")
        menu.append("打开接收文件夹", "app.open-downloads")
        menu.append("退出窗口", "app.quit")
        button = Gtk.MenuButton()
        button.set_menu_model(menu)
        button.set_image(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON))
        header.pack_end(button)
        self.set_titlebar(header)
        self.connect("destroy", lambda _: app.quit())

    def reload(self):
        self.web.reload()

    def open_downloads(self):
        DOWNLOADS.mkdir(parents=True, exist_ok=True)
        try:
            Gio.AppInfo.launch_default_for_uri(DOWNLOADS.as_uri(), None)
        except Exception:
            pass

    def quit_window(self):
        self.close()


class Application(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.window = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        reload_action = Gio.SimpleAction.new("reload", None)
        reload_action.connect("activate", lambda *_: self.window and self.window.reload())
        self.add_action(reload_action)
        downloads_action = Gio.SimpleAction.new("open-downloads", None)
        downloads_action.connect("activate", lambda *_: self.window and self.window.open_downloads())
        self.add_action(downloads_action)
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: self.quit())
        self.add_action(quit_action)

    def do_activate(self):
        ensure_service()
        if self.window is None:
            self.window = Window(self)
        self.window.present()


def main():
    # The GUI needs a display; fail with a useful message instead of a GTK crash.
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        print("纸飞机 Linux 桌面版需要图形会话（DISPLAY 或 WAYLAND_DISPLAY）。", file=sys.stderr)
        return 1
    app = Application()
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
