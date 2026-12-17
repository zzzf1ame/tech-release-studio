from dataclasses import dataclass
from pathlib import Path
import subprocess
from typing import Iterable


@dataclass(frozen=True)
class ChangeSet:
    base: str
    head: str
    commits: tuple[str, ...]
    changed_files: tuple[str, ...]
    diff: str


def git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def collect_changes(base: str, head: str) -> ChangeSet:
    commits = tuple(
        line
        for line in git("log", "--format=%s", f"{base}..{head}").splitlines()
        if line
    )
    changed_files = tuple(
        line
        for line in git("diff", "--name-only", base, head).splitlines()
        if line
    )
    diff = git("diff", "--stat", "--unified=2", base, head)
    return ChangeSet(
        base=base,
        head=head,
        commits=commits,
        changed_files=changed_files,
        diff=diff,
    )


def classify_files(files: Iterable[str]) -> dict[str, list[str]]:
    groups = {"code": [], "tests": [], "docs": [], "config": [], "other": []}
    code_suffixes = {".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".c", ".cpp", ".h", ".rb", ".php", ".cs"}
    test_markers = ("test", "tests", "__tests__", "spec")
    for file in files:
        lower = file.lower()
        if any(marker in lower for marker in test_markers):
            groups["tests"].append(file)
        elif lower.endswith((".md", ".mdx", ".rst", ".txt")):
            groups["docs"].append(file)
        elif lower.endswith((".toml", ".yaml", ".yml", ".json", ".ini", ".cfg", ".lock")):
            groups["config"].append(file)
        elif Path(file).suffix.lower() in code_suffixes:
            groups["code"].append(file)
        else:
            groups["other"].append(file)
    return groups


def title_from_changes(changes: ChangeSet, language: str) -> str:
    if changes.commits:
        if language == "zh":
            return f"本次发布：{changes.commits[0]}"
        return f"What's changed: {changes.commits[0]}"
    if language == "zh":
        return f"{changes.base} 到 {changes.head} 的发布更新"
    return f"Release update from {changes.base} to {changes.head}"


def generate_article(changes: ChangeSet, language: str) -> str:
    title = title_from_changes(changes, language)
    groups = classify_files(changes.changed_files)
    commit_lines = "\n".join(f"- {commit}" for commit in changes.commits) or "- No commit messages found"
    file_lines = "\n".join(f"- `{file}`" for file in changes.changed_files) or "- No changed files found"

    if language == "zh":
        summary = "本次更新覆盖了实现、文档、测试或配置层面的变化，下面是可直接用于发布的说明。"
        return f"""# {title}

## 概览

{summary}

## 包含的提交

{commit_lines}

## 主要变更文件

{file_lines}

## 工程影响

- 代码文件：{len(groups["code"])}
- 测试文件：{len(groups["tests"])}
- 文档文件：{len(groups["docs"])}
- 配置文件：{len(groups["config"])}

## 发布检查

- [ ] 已运行最小化测试
- [ ] 已确认破坏性变更
- [ ] 已更新用户可见文档
- [ ] 已核对发布产物

## 变更统计

```text
{changes.diff or "No diff summary available"}
```
"""

    return f"""# {title}

## Overview

This release includes implementation, documentation, test, or configuration changes.

## Commits

{commit_lines}

## Changed files

{file_lines}

## Engineering impact

- Code: {len(groups["code"])}
- Tests: {len(groups["tests"])}
- Docs: {len(groups["docs"])}
- Config: {len(groups["config"])}

## Release checklist

- [ ] Minimum test suite passes
- [ ] Breaking changes are confirmed
- [ ] User-facing documentation is updated
- [ ] Release artifacts are verified

## Diff summary

```text
{changes.diff or "No diff summary available"}
```
"""


def generate_release_notes(changes: ChangeSet, language: str) -> str:
    heading = "变更记录" if language == "zh" else "Changelog"
    commits = "\n".join(f"- {commit}" for commit in changes.commits) or "- None"
    return f"## {heading}\n\n{commits}\n"


def generate_social(changes: ChangeSet, language: str) -> str:
    title = title_from_changes(changes, language)
    count = len(changes.changed_files)
    if language == "zh":
        return f"{title}\n\n本次共更新 {count} 个文件，包含提交、工程影响与发布检查清单。\n\n#开源 #开发工具 #Git\n"
    return f"{title}\n\nThis release updated {count} files and includes commits, engineering impact, and a release checklist.\n\n#opensource #devtools #git\n"


def write_outputs(changes: ChangeSet, out_dir: Path, language: str) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs = {
        "article.md": generate_article(changes, language),
        "CHANGELOG.md": generate_release_notes(changes, language),
        "social.md": generate_social(changes, language),
    }
    written = []
    for name, content in outputs.items():
        path = out_dir / name
        path.write_text(content, encoding="utf-8")
        written.append(path)
    return written
