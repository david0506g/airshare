#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$ROOT/.." && pwd)"
VERSION="$(PYTHONPATH="$REPO/shared" python3 -c 'from airshare import __version__; print(__version__)')"
PKG="$ROOT/.deb-root"
DIST="$ROOT/dist"
DEB="$DIST/airshare_${VERSION}_all.deb"
rm -rf "$PKG"
mkdir -p "$PKG/DEBIAN" "$PKG/usr/lib/airshare" "$PKG/usr/bin" "$PKG/usr/lib/systemd/user" \
  "$PKG/usr/share/applications" "$PKG/usr/share/icons/hicolor/512x512/apps" "$PKG/usr/share/doc/airshare" "$DIST"

cp -R "$REPO/shared/airshare" "$PKG/usr/lib/airshare/airshare"
find "$PKG/usr/lib/airshare/airshare" -type d -name __pycache__ -prune -exec rm -rf {} +
install -m 755 "$ROOT/airshare-Launcher" "$PKG/usr/lib/airshare/airshare-backend"
install -m 755 "$ROOT/app/airshare-linux.py" "$PKG/usr/lib/airshare/airshare-linux"
install -m 755 "$ROOT/airshare.service" "$PKG/usr/lib/systemd/user/airshare.service"
install -m 644 "$ROOT/airshare.desktop" "$PKG/usr/share/applications/airshare.desktop"
install -m 644 "$REPO/shared/airshare/web/icons/icon-512.png" "$PKG/usr/share/icons/hicolor/512x512/apps/airshare.png"
install -m 644 "$REPO/LICENSE" "$PKG/usr/share/doc/airshare/LICENSE"
install -m 644 "$REPO/README.md" "$PKG/usr/share/doc/airshare/README.md"

cat > "$PKG/usr/bin/airshare" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /usr/lib/airshare/airshare-linux "$@"
EOF
chmod 755 "$PKG/usr/bin/airshare"

cat > "$PKG/DEBIAN/control" <<EOF
Package: airshare
Version: $VERSION
Section: net
Priority: optional
Architecture: all
Maintainer: AirShare contributors <david0506@qq.com>
Depends: python3 (>= 3.9), python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1
Recommends: xdg-utils
Homepage: https://gitee.com/david0506/airshare
Description: 纸飞机 (AirShare) 局域网文件互传
 局域网文件传输工具。桌面端常驻后台，手机通过浏览器“手机互传”加入；
 文件只在本地网络流动，不经过云端。
EOF
(cd "$PKG" && find usr -type f -print0 | xargs -0 md5sum > DEBIAN/md5sums)
(cd "$PKG" && find usr -type d -print0 | xargs -0 chmod 755)
find "$PKG" -name '._*' -delete
xattr -cr "$PKG" 2>/dev/null || true
(cd "$PKG/DEBIAN" && COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata --uid 0 --gid 0 -czf "$ROOT/control.tar.gz" .)
(cd "$PKG" && COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata --uid 0 --gid 0 -czf "$ROOT/data.tar.gz" usr)
python3 - "$DEB" "$ROOT/control.tar.gz" "$ROOT/data.tar.gz" <<'PYARCHIVE'
import sys
import time
from pathlib import Path

out = Path(sys.argv[1])
members = [
    ("debian-binary", b"2.0\n"),
    ("control.tar.gz", Path(sys.argv[2]).read_bytes()),
    ("data.tar.gz", Path(sys.argv[3]).read_bytes()),
]
with out.open("wb") as fh:
    fh.write(b"!<arch>\n")
    for name, data in members:
        header = (
            f"{name:<16}{int(time.time()):<12}{0:<6}{0:<6}{100644:<8}{len(data):<10}`\n"
        ).encode("ascii")
        fh.write(header)
        fh.write(data)
        if len(data) % 2:
            fh.write(b"\n")
PYARCHIVE
rm -f "$ROOT/control.tar.gz" "$ROOT/data.tar.gz"
echo "DEB: $DEB"
shasum -a 256 "$DEB"
