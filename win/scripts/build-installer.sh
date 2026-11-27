#!/bin/bash
# Cross-build the native Windows tray + service installer from macOS/Linux.
# Requires: .NET 10 SDK, MinGW-w64, NSIS (makensis), unzip.
set -euo pipefail
WIN_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REPO_ROOT="$(cd "$WIN_ROOT/.." && pwd)"
SHARED_ROOT="$REPO_ROOT/shared"
VERSION="$(python3 - <<PY
import re
from pathlib import Path
text = Path("$SHARED_ROOT/airshare/__init__.py").read_text()
print(re.search(r'__version__\\s*=\\s*"([^"]+)"', text).group(1))
PY
)"
DOTNET="${DOTNET:-dotnet}"
CC="${CC:-x86_64-w64-mingw32-gcc}"
WINDRES="${WINDRES:-x86_64-w64-mingw32-windres}"
MAKENSIS="${MAKENSIS:-makensis}"
STAGE="$REPO_ROOT/build/native-win/stage"
OUT="$REPO_ROOT/dist/AirShare-${VERSION}-Windows-Setup.exe"

rm -rf "$REPO_ROOT/build/native-win"
mkdir -p "$STAGE/tray" "$STAGE/service" "$STAGE/runtime"

echo "==> 编译原生 Windows 服务 ($VERSION)"
(
  cd "$WIN_ROOT/service"
  "$WINDRES" service.rc -O coff -o service.res
  "$CC" -O2 -municode -static -Wall -Wextra \
    AirShareService.c service.res \
    -o "$STAGE/service/AirShareService.exe" \
    -ladvapi32 -lshell32
)

echo "==> 发布 WinForms 托盘程序"
rm -rf "$WIN_ROOT/tray/publish"
"$DOTNET" publish "$WIN_ROOT/tray/AirShareTray.csproj" \
  -c Release -o "$WIN_ROOT/tray/publish" \
  -p:EnableWindowsTargeting=true \
  -p:SelfContained=false \
  -p:DebugType=None -p:DebugSymbols=false
cp -R "$WIN_ROOT/tray/publish/." "$STAGE/tray/"

echo "==> 组装自带 Python 运行时"
unzip -q "$WIN_ROOT/vendor/python-3.13.17-embed-amd64.zip" -d "$STAGE/runtime"
cp -R "$SHARED_ROOT/airshare" "$STAGE/runtime/airshare"
find "$STAGE/runtime/airshare" -type d -name __pycache__ -prune -exec rm -rf {} +
cp "$REPO_ROOT/licenses/Windows-Python-LICENSE.txt" "$STAGE/runtime/LICENSE-PYTHON.txt"

echo "==> 复制安装辅助文件"
cp "$WIN_ROOT/vendor/MicrosoftEdgeWebview2Setup.exe" "$STAGE/"
cp "$WIN_ROOT/installer/Ensure-DotNet.ps1" "$STAGE/"
cp "$WIN_ROOT/README-Windows.txt" "$STAGE/README.txt"
cp "$REPO_ROOT/THIRD_PARTY_NOTICES.md" "$STAGE/README-THIRD-PARTY.md"
cp "$REPO_ROOT/LICENSE" "$STAGE/LICENSE.txt"
mkdir -p "$STAGE/licenses"
cp "$WIN_ROOT/licenses/"* "$STAGE/licenses/"

echo "==> 构建安装包"
mkdir -p "$REPO_ROOT/dist"
rm -f "$OUT"
"$MAKENSIS" -V2 \
  -DSTAGE="$STAGE" \
  -DOUTFILE="$OUT" \
  -DAPP_VERSION="$VERSION" \
  "$WIN_ROOT/installer/AirShare.nsi"

echo
echo "Built:"
ls -lh "$OUT"
shasum -a 256 "$OUT"
