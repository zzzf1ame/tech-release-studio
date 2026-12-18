#!/usr/bin/env bash
# Tech Release Studio 演示脚本
# 用法: bash demo.sh
# 素材：../demo-shop（中文提交历史的示例项目）
# 想看英文仓库的效果，把第一个参数换成 ../paper-check

set -e
export PYTHONIOENCODING=utf-8

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PARENT="$(dirname "$HERE")"
REPO="${1:-$PARENT/demo-shop}"
BASE="${2:-a828c52}"
VER="${3:-0.4.0}"

line() { printf '\n\033[1;36m%s\033[0m\n' "$1"; }
cmd()  { printf '\033[0;90m$ %s\033[0m\n' "$1"; }

# ─────────────────────────────────────────────
line "① 只看，不落盘：这段区间里到底改了什么"
cmd "trs analyze --base $BASE --head HEAD --repo ../demo-shop --current-version $VER"
python -m tech_release_studio analyze \
    --base "$BASE" --head HEAD --repo "$REPO" --current-version "$VER"

# ─────────────────────────────────────────────
line "② 机器可读出口：给脚本和 CI 用"
cmd "trs analyze ... --format json"
python -m tech_release_studio analyze \
    --base "$BASE" --head HEAD --repo "$REPO" \
    --current-version "$VER" --format json \
  | python -c "
import json, sys
d = json.load(sys.stdin)
for c in d['commits']:
    print(f\"  {c['category']:6s} {c['subject']}\")
print()
print('  current_version   :', d['current_version'])
print('  suggested_bump    :', d['suggested_bump'])
print('  suggested_version :', d['suggested_version'])
"

# ─────────────────────────────────────────────
line "③ 一次生成全套发布物料"
OUT="$HERE/demo-output"
rm -rf "$OUT"
cmd "trs generate --base $BASE --head HEAD --repo ../demo-shop --language zh --out demo-output"
python -m tech_release_studio generate \
    --base "$BASE" --head HEAD --repo "$REPO" \
    --language zh --current-version "$VER" --release-version v0.5.0 \
    --out "$OUT" > /dev/null

echo
echo "  生成的文件："
for f in CHANGELOG.md pull_request.md article.md social.md release.json; do
    size=$(wc -c < "$OUT/$f" | tr -d ' ')
    printf '    %-18s %6s bytes\n' "$f" "$size"
done

# ─────────────────────────────────────────────
line "④ 中文 CHANGELOG：分类标题汉化，动词也翻了"
cmd "cat demo-output/CHANGELOG.md"
cat "$OUT/CHANGELOG.md"

# ─────────────────────────────────────────────
line "⑤ 一份能直接发出去的 PR 描述"
cmd "cat demo-output/pull_request.md"
cat "$OUT/pull_request.md"

# ─────────────────────────────────────────────
line "⑥ 纯本地运行：不上传任何代码或 diff"
cmd "trs --version"
python -m tech_release_studio --version
printf '  依赖数: %s\n' "$(python -m pip show tech-release-studio 2>/dev/null | grep -c '^Requires:')"

echo
printf '\033[1;32m全部完成。产物在 %s\033[0m\n' "$OUT"
