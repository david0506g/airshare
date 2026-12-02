#!/bin/bash
# Publish an AirShare release to the public download repository.
#
# The source repository is private; only installers are published here.
# Requires a Gitee personal access token with projects permission:
#   export GITEE_TOKEN=xxxxxxxx
#
# Usage:
#   ./scripts/publish_gitee_release.sh <tag> <release-name> <notes.md> <file...>
#
# Example:
#   GITEE_TOKEN=... ./scripts/publish_gitee_release.sh \
#     macos-v0.2.0 "纸飞机 macOS 0.2.0" Docs/releases/macos-0.2.0.md \
#     dist/纸飞机-0.2.0.dmg dist/纸飞机-0.2.0.sha256
set -euo pipefail

OWNER="${GITEE_OWNER:-david0506}"
REPO="${GITEE_REPO:-airshare-Releases}"
API="https://gitee.com/api/v5/repos/${OWNER}/${REPO}"

if [[ -z "${GITEE_TOKEN:-}" ]]; then
  echo "缺少 GITEE_TOKEN 环境变量（Gitee → 设置 → 私人令牌，勾选 projects 权限）。" >&2
  exit 1
fi
if [[ $# -lt 4 ]]; then
  echo "用法: $0 <tag> <release-name> <notes.md> <file...>" >&2
  exit 1
fi

TAG="$1"
NAME="$2"
NOTES="$3"
shift 3
FILES=("$@")

for file in "${FILES[@]}"; do
  [[ -f "$file" ]] || { echo "找不到文件: $file" >&2; exit 1; }
done

echo "==> 查询是否已存在 $TAG"
EXISTING=$(curl -sS "${API}/releases/tags/${TAG}?access_token=${GITEE_TOKEN}" || true)
RELEASE_ID=$(printf '%s' "$EXISTING" | python3 -c 'import json,sys
try:
    data = json.load(sys.stdin)
    print(data.get("id", ""))
except Exception:
    print("")' 2>/dev/null || true)

if [[ -z "$RELEASE_ID" ]]; then
  echo "==> 创建发行版 $TAG"
  CREATE=$(curl -sS -X POST "${API}/releases" \
    -d "access_token=${GITEE_TOKEN}" \
    -d "tag_name=${TAG}" \
    -d "name=${NAME}" \
    -d "target_commitish=master" \
    --data-urlencode "body@${NOTES}")
  RELEASE_ID=$(printf '%s' "$CREATE" | python3 -c 'import json,sys
try:
    print(json.load(sys.stdin)["id"])
except Exception:
    print("")' 2>/dev/null || true)
  if [[ -z "$RELEASE_ID" ]]; then
    echo "创建发行版失败：" >&2
    printf '%s\n' "$CREATE" >&2
    exit 1
  fi
  echo "released id=${RELEASE_ID}"
else
  echo "==> 已存在，复用 id=${RELEASE_ID}"
fi

for file in "${FILES[@]}"; do
  echo "==> 上传 $(basename "$file")"
  curl -sS -X POST "${API}/releases/${RELEASE_ID}/attach_files" \
    -F "access_token=${GITEE_TOKEN}" \
    -F "file=@${file}" \
    | python3 -c 'import json,sys
try:
    data = json.load(sys.stdin)
    print("   ->", data.get("browser_download_url") or data)
except Exception:
    print("   -> 上传响应无法解析")'
done

echo "==> 完成：https://gitee.com/${OWNER}/${REPO}/releases/tag/${TAG}"
