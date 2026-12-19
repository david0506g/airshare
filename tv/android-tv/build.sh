#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$ROOT/../.." && pwd)"
TOOLS="${AIRSHARE_ANDROID_TOOLS:-}"
if [[ -z "$TOOLS" ]]; then
  for candidate in "$REPO/../tvguard/android/tools" "$REPO/tvguard/android/tools" "$HOME/tvguard/android/tools"; do
    if [[ -d "$candidate/sdk/build-tools" ]]; then TOOLS="$candidate"; break; fi
  done
fi
if [[ -z "$TOOLS" || ! -d "$TOOLS/sdk" ]]; then
  echo "缺少 Android 工具链。设置 AIRSHARE_ANDROID_TOOLS 指向包含 sdk/ 和 amazon-corretto-17.jdk/ 的目录。" >&2
  exit 1
fi
JAVA_HOME="${JAVA_HOME:-$TOOLS/amazon-corretto-17.jdk/Contents/Home}"
SDK="${ANDROID_HOME:-$TOOLS/sdk}"
BT="$SDK/build-tools/35.0.0"
AJAR="$SDK/platforms/android-35/android.jar"
export JAVA_HOME
export PATH="$JAVA_HOME/bin:$PATH"
BUILD="$ROOT/build"
DIST="$ROOT/dist"
KEYSTORE="${AIRSHARE_TV_KEYSTORE:-$ROOT/release/airshare-tv.jks}"
KEY_PASS="${AIRSHARE_TV_KEY_PASSWORD:-airshare-tv}"
KEY_ALIAS="${AIRSHARE_TV_KEY_ALIAS:-airshare-tv}"

for tool in "$BT/aapt2" "$BT/d8" "$BT/zipalign" "$BT/apksigner" "$JAVA_HOME/bin/javac" "$AJAR"; do
  [[ -e "$tool" ]] || { echo "缺少构建工具：$tool" >&2; exit 1; }
done

rm -rf "$BUILD"
mkdir -p "$BUILD/gen" "$BUILD/classes" "$BUILD/dex" "$BUILD/native" "$DIST"
VERSION="$(sed -n 's/.*android:versionName="\([^"]*\)".*/\1/p' "$ROOT/app/src/main/AndroidManifest.xml" | head -1)"
echo "==> 编译 Android TV $VERSION"
"$BT/aapt2" compile --dir "$ROOT/app/src/main/res" -o "$BUILD/res.zip"
"$BT/aapt2" link -o "$BUILD/base.apk" -I "$AJAR" \
  --manifest "$ROOT/app/src/main/AndroidManifest.xml" \
  --java "$BUILD/gen" --auto-add-overlay \
  -A "$ROOT/app/src/main/assets" -R "$BUILD/res.zip"
find "$ROOT/app/src/main/java" "$BUILD/gen" -name '*.java' > "$BUILD/sources.txt"
"$JAVA_HOME/bin/javac" -encoding UTF-8 -source 8 -target 8 -Xlint:-options \
  -bootclasspath "$AJAR:$BT/core-lambda-stubs.jar" -classpath "$AJAR" -d "$BUILD/classes" @"$BUILD/sources.txt"
find "$BUILD/classes" -name '*.class' > "$BUILD/classes.txt"
"$BT/d8" --lib "$AJAR" --min-api 24 --output "$BUILD/dex" @"$BUILD/classes.txt"
(cd "$BUILD/dex" && zip -qj "$BUILD/base.apk" classes.dex)
"$BT/zipalign" -f -p 4 "$BUILD/base.apk" "$BUILD/aligned.apk"

mkdir -p "$(dirname "$KEYSTORE")"
if [[ ! -f "$KEYSTORE" ]]; then
  echo "==> 生成开发签名（发布前请换成并备份正式 keystore）"
  "$JAVA_HOME/bin/keytool" -genkeypair -v \
    -keystore "$KEYSTORE" -alias "$KEY_ALIAS" -keyalg RSA -keysize 2048 -validity 10000 \
    -storepass "$KEY_PASS" -keypass "$KEY_PASS" \
    -dname "CN=AirShare TV, OU=AirShare, O=AirShare, L=Local, ST=Local, C=CN" >/dev/null
fi
OUT="$DIST/AirShareTV-$VERSION.apk"
"$BT/apksigner" sign --ks "$KEYSTORE" --ks-key-alias "$KEY_ALIAS" \
  --ks-pass "pass:$KEY_PASS" --key-pass "pass:$KEY_PASS" --out "$OUT" "$BUILD/aligned.apk"
"$BT/apksigner" verify --verbose "$OUT" | head -5
shasum -a 256 "$OUT"
echo "APK: $OUT"
