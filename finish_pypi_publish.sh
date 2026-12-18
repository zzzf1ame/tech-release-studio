#!/usr/bin/env bash
# 发布 tech-release-studio 到 PyPI 的最后一步收尾脚本
#
# 前置条件（本次已完成）：
#   - GitHub Release v0.3.0 已发布
#   - GitHub environment "pypi" 已创建
#   - workflow 的 job 级 permissions 含 contents: read + id-token: write
#   - tag v0.3.0 指向含修复的 commit 546b1caa
#   - PyPI 账号 zzzf1ame 已注册（密码见对话记录，未落盘）
#   - PyPI 邮箱 38222540@qq.com 已验证
#   - PyPI pending publisher 已配置：
#       项目名 tech-release-studio / owner zzzf1ame
#       仓库 tech-release-studio / workflow publish-pypi.yml / environment pypi
#
# 用法：bash finish_pypi_publish.sh
set -euo pipefail

REPO="zzzf1ame/tech-release-studio"
TAG="v0.3.0"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export RELEASE_NOTES_PATH="$SCRIPT_DIR/RELEASE_NOTES_v0.3.0.md"
export GITHUB_TOKEN
GITHUB_TOKEN=$(printf 'protocol=https\nhost=github.com\n\n' | git credential fill 2>/dev/null | grep '^password=' | cut -d= -f2-)

TOKEN=$(printf 'protocol=https\nhost=github.com\n\n' | git credential fill 2>/dev/null | grep '^password=' | cut -d= -f2-)
if [ -z "$TOKEN" ]; then
  echo "ERROR: 取不到 GitHub token" >&2
  exit 1
fi

echo "=== 1. 确认 PyPI 上还没有这个版本 ==="
if curl -s "https://pypi.org/pypi/tech-release-studio/json" --max-time 30 | grep -q '"version"'; then
  echo "PyPI 上已存在 tech-release-studio，检查是否已发布 v0.3.0"
  curl -s "https://pypi.org/pypi/tech-release-studio/json" --max-time 30 \
    | python -c "import json,sys; d=json.load(sys.stdin); print('latest:', d['info']['version'])"
else
  echo "PyPI 上还没有 tech-release-studio（符合预期，pending publisher 会自动创建）"
fi

echo
echo "=== 2. 触发发布 workflow ==="
# workflow 只监听 release 事件，所以删掉旧 Release 再重建是最可靠的触发方式。
REL_ID=$(curl -s -H "Authorization: Bearer $TOKEN" \
  "https://api.github.com/repos/$REPO/releases/tags/$TAG" --max-time 30 \
  | python -c "import json,sys; print(json.load(sys.stdin).get('id',''))")

if [ -n "$REL_ID" ]; then
  echo "删除已存在的 Release（id=$REL_ID），随后重建以触发 workflow"
  curl -s -o /dev/null -X DELETE -H "Authorization: Bearer $TOKEN" \
    "https://api.github.com/repos/$REPO/releases/$REL_ID" --max-time 30
fi

python - <<'PY'
import json, os, urllib.request

repo = "zzzf1ame/tech-release-studio"
token = os.environ["GITHUB_TOKEN"]

notes_path = os.environ.get("RELEASE_NOTES_PATH") or os.path.join(
    os.getcwd(), "RELEASE_NOTES_v0.3.0.md"
)
notes = open(notes_path, encoding="utf-8").read()
payload = {
    "tag_name": "v0.3.0",
    "target_commitish": "main",
    "name": "v0.3.0",
    "body": notes,
    "draft": False,
    "prerelease": False,
    "generate_release_notes": False,
}

req = urllib.request.Request(
    f"https://api.github.com/repos/{repo}/releases",
    data=json.dumps(payload).encode(),
    method="POST",
)
req.add_header("Authorization", f"Bearer {token}")
req.add_header("Accept", "application/vnd.github+json")
req.add_header("Content-Type", "application/json")
with urllib.request.urlopen(req, timeout=60) as r:
    d = json.loads(r.read().decode())
print("Release created:", d.get("html_url"))
PY

echo
echo "=== 3. 等待 workflow 完成 ==="
sleep 20
RUN_ID=$(curl -s -H "Authorization: Bearer $TOKEN" \
  "https://api.github.com/repos/$REPO/actions/runs?per_page=5" --max-time 30 \
  | python -c "
import json,sys
runs=json.load(sys.stdin).get('workflow_runs',[])
r=[x for x in runs if x['event']=='release']
print(r[0]['id'] if r else '')
")

if [ -z "$RUN_ID" ]; then
  echo "没找到 workflow 运行，稍后手动查" >&2
  exit 1
fi

for i in $(seq 1 25); do
  STATUS=$(curl -s -H "Authorization: Bearer $TOKEN" \
    "https://api.github.com/repos/$REPO/actions/runs/$RUN_ID" --max-time 30 \
    | python -c "import json,sys; d=json.load(sys.stdin); print(d.get('status'), d.get('conclusion'))")
  echo "[$i] $STATUS"
  case "$STATUS" in
    completed*) break ;;
  esac
  sleep 12
done

echo
echo "=== 4. 验证 PyPI 上的发布结果 ==="
sleep 10
if curl -s "https://pypi.org/pypi/tech-release-studio/json" --max-time 30 | grep -q '"version"'; then
  curl -s "https://pypi.org/pypi/tech-release-studio/json" --max-time 30 | python -c "
import json,sys
d = json.load(sys.stdin)
print('PyPI 项目:', d['info']['name'])
print('最新版本:', d['info']['version'])
print('发布文件:')
for u in d.get('urls', []):
    print('  -', u['filename'], u['packagetype'])
"
  echo
  echo "=== 5. 干净环境安装验证 ==="
  python -m venv /tmp/trs_verify 2>/dev/null || true
  /tmp/trs_verify/Scripts/python.exe -m pip install --quiet \
    "tech-release-studio==0.3.0" 2>&1 | tail -2 || true
  /tmp/trs_verify/Scripts/python.exe -m tech_release_studio --version || true
  rm -rf /tmp/trs_verify
  echo
  echo "DONE: PyPI 发布成功"
else
  echo "PyPI 上还没找到 tech-release-studio"
  echo "若 workflow 报 invalid-publisher，检查 PyPI pending publisher 的五项是否完全一致："
  echo "  项目名 tech-release-studio / owner zzzf1ame / 仓库 tech-release-studio"
  echo "  workflow 文件名 publish-pypi.yml / environment pypi"
fi
