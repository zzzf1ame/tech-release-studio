#!/usr/bin/env bash
# 发布 tech-release-studio 到 PyPI 的收尾脚本
#
# 前置条件（均已完成）：
#   - GitHub environment "pypi" 已创建
#   - workflow 的 job 级 permissions 含 contents: read + id-token: write
#   - PyPI 账号 zzzf1ame 已注册，邮箱 38222540@qq.com 已验证
#   - PyPI Trusted Publishing 已配置（五项须完全一致）：
#       项目名 tech-release-studio / owner zzzf1ame
#       仓库 tech-release-studio / workflow publish-pypi.yml / environment pypi
#
# 用法：
#   bash finish_pypi_publish.sh <tag> <release-notes-file>
# 例如：
#   bash finish_pypi_publish.sh v0.3.2 RELEASE_NOTES_v0.3.2.md
#
# 注意：本机 git push 会报 "Recv failure: Connection was reset"，传输层
# 与 github.com 的 TLS 握手过不去，所以推送、tag、release 全部走 GitHub
# API（push_via_api.py / tag_via_api.py / release_via_api.py）。
#
# 历史版本：
#   v0.3.0 — 2026-12-18 发布
#   v0.3.1 — 2026-12-19 发布
set -euo pipefail

REPO="zzzf1ame/tech-release-studio"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

TAG="${1:-}"
NOTES="${2:-}"
if [ -z "$TAG" ] || [ -z "$NOTES" ]; then
  echo "用法: bash finish_pypi_publish.sh <tag> <release-notes-file>" >&2
  echo "例如: bash finish_pypi_publish.sh v0.3.2 RELEASE_NOTES_v0.3.2.md" >&2
  exit 2
fi
if [ ! -f "$NOTES" ]; then
  echo "ERROR: 找不到 release notes 文件: $NOTES" >&2
  exit 1
fi

# 版本号从包本身读取，不靠手写，避免 pyproject / __init__ / tag 三处不一致
VERSION=$(python -c "import sys; sys.path.insert(0,'$SCRIPT_DIR'); import tech_release_studio; print(tech_release_studio.__version__)")
EXPECTED_TAG="v$VERSION"
if [ "$TAG" != "$EXPECTED_TAG" ]; then
  echo "ERROR: tag $TAG 与包版本 $VERSION 不符（应为 $EXPECTED_TAG）" >&2
  echo "       改版本请改 tech_release_studio/__init__.py，再同步 CHANGELOG.md" >&2
  exit 1
fi

TOKEN=$(printf 'protocol=https\nhost=github.com\n\n' | git credential fill 2>/dev/null | grep '^password=' | cut -d= -f2- || true)
if [ -z "$TOKEN" ]; then
  echo "ERROR: 取不到 GitHub token" >&2
  exit 1
fi
export GITHUB_TOKEN="$TOKEN"

echo "=== 1. 确认 PyPI 上的现状 ==="
curl -s "https://pypi.org/pypi/tech-release-studio/json" --max-time 30 | python -c "
import json,sys
try:
    d=json.load(sys.stdin)
except Exception:
    print('  PyPI 上还没有这个项目')
    raise SystemExit(0)
print('  PyPI 最新版本:', d['info']['version'])
print('  已有版本:', ', '.join(d.get('releases',{}).keys()) or '(无)')
"

echo
echo "=== 2. 推送 main 上的提交 ==="
cd "$SCRIPT_DIR"
if [ -n "$(git rev-list --reverse origin/main..HEAD 2>/dev/null)" ]; then
  python push_via_api.py
  # API 重建的提交本地/远端 SHA 不同，推完必须归位，否则下一轮会重复推送
  python push_via_api.py --realign-only
else
  echo "  main 与远端一致，无需推送"
fi

echo
echo "=== 3. 打 tag $TAG ==="
python tag_via_api.py "$TAG"

echo
echo "=== 4. 创建 Release 并触发发布 workflow ==="
python release_via_api.py "$TAG" "$NOTES"

echo
echo "=== 5. 验证 PyPI 上的发布结果 ==="
sleep 10
if curl -s "https://pypi.org/pypi/tech-release-studio/json" --max-time 30 \
    | python -c "
import json,sys
d=json.load(sys.stdin)
v=d['info']['version']
print('  PyPI 最新版本:', v)
print('  发布文件:')
for u in d.get('urls',[]):
    print('    -', u['filename'], u['packagetype'])
sys.exit(0 if v=='$VERSION' else 1)
"; then
  echo
  echo "=== 6. 干净环境安装验证 ==="
  VENV="/tmp/trs_verify_${VERSION}"
  rm -rf "$VENV"
  python -m venv "$VENV" 2>/dev/null || true
  "$VENV/Scripts/python.exe" -m pip install --quiet "tech-release-studio==$VERSION" 2>&1 | tail -2 || true
  "$VENV/Scripts/python.exe" -m tech_release_studio --version || true
  rm -rf "$VENV"
  echo
  echo "DONE: tech-release-studio $VERSION 已发布到 PyPI"
else
  echo "ERROR: PyPI 上还没找到 $VERSION" >&2
  echo "若 workflow 报 invalid-publisher，检查 PyPI publisher 五项是否完全一致：" >&2
  echo "  项目名 tech-release-studio / owner zzzf1ame / 仓库 tech-release-studio" >&2
  echo "  workflow 文件名 publish-pypi.yml / environment pypi" >&2
  exit 1
fi
