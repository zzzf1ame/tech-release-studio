from dataclasses import asdict, dataclass
from pathlib import Path
import re
import subprocess
from typing import Iterable


CONVENTIONAL_COMMIT = re.compile(
    r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]+)\))?(?P<breaking>!)?:\s*(?P<subject>.+)$",
    re.IGNORECASE,
)
COMMIT_CATEGORIES = {
    "feat": "Features",
    "fix": "Fixes",
    "perf": "Performance",
    "refactor": "Maintenance",
    "docs": "Documentation",
    "test": "Maintenance",
    "build": "Maintenance",
    "ci": "Maintenance",
    "chore": "Maintenance",
    "style": "Maintenance",
    "revert": "Maintenance",
}


@dataclass(frozen=True)
class Commit:
    message: str
    category: str
    scope: str | None
    breaking: bool


@dataclass(frozen=True)
class ChangeSet:
    base: str
    head: str
    commits: tuple[str, ...]
    changed_files: tuple[str, ...]
    diff: str
    commit_bodies: tuple[str, ...] = ()
    insertions: int = 0
    deletions: int = 0

    @property
    def parsed_commits(self) -> tuple[Commit, ...]:
        parsed = []
        for index, message in enumerate(self.commits):
            body = self.commit_bodies[index] if index < len(self.commit_bodies) else ""
            match = CONVENTIONAL_COMMIT.match(message)
            breaking = bool(match and match.group("breaking")) or bool(
                re.search(r"^BREAKING CHANGE:", body, re.MULTILINE | re.IGNORECASE)
            )
            category = match.group("type").lower() if match else "other"
            parsed.append(
                Commit(
                    message=message,
                    category=category,
                    scope=match.group("scope") if match else None,
                    breaking=breaking,
                )
            )
        return tuple(parsed)

    @property
    def suggested_bump(self) -> str:
        commits = self.parsed_commits
        if any(commit.breaking for commit in commits):
            return "major"
        if any(commit.category == "feat" for commit in commits):
            return "minor"
        if any(commit.category in {"fix", "perf"} for commit in commits):
            return "patch"
        return "none"


def git(*args: str, cwd: Path | None = None) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def collect_changes(base: str, head: str, repo: Path | None = None) -> ChangeSet:
    commits_and_bodies = git(
        "log", "--format=%s%x1f%b%x1e", f"{base}..{head}", cwd=repo
    )
    entries = [entry for entry in commits_and_bodies.split("\x1e") if entry.strip()]
    commits = []
    bodies = []
    for entry in entries:
        message, separator, body = entry.strip().partition("\x1f")
        commits.append(message.strip())
        bodies.append(body.strip() if separator else "")

    changed_files = tuple(
        line
        for line in git("diff", "--name-only", base, head, cwd=repo).splitlines()
        if line
    )
    diff = git("diff", "--stat", base, head, cwd=repo)
    numstat = git("diff", "--numstat", base, head, cwd=repo)
    insertions = deletions = 0
    for line in numstat.splitlines():
        added, removed, _ = line.split("\t", 2)
        if added.isdigit():
            insertions += int(added)
        if removed.isdigit():
            deletions += int(removed)

    return ChangeSet(
        base=base,
        head=head,
        commits=tuple(commits),
        changed_files=changed_files,
        diff=diff,
        commit_bodies=tuple(bodies),
        insertions=insertions,
        deletions=deletions,
    )


def classify_files(files: Iterable[str]) -> dict[str, list[str]]:
    groups = {"code": [], "tests": [], "docs": [], "config": [], "other": []}
    code_suffixes = {
        ".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java",
        ".c", ".cpp", ".h", ".rb", ".php", ".cs", ".swift", ".kt",
    }
    for file in files:
        path = Path(file)
        lower = file.lower()
        parts = {part.lower() for part in path.parts}
        name = path.name.lower()
        if parts.intersection({"test", "tests", "__tests__", "spec", "specs"}) or name.startswith(("test_", "spec_")):
            groups["tests"].append(file)
        elif lower.endswith((".md", ".mdx", ".rst", ".txt")):
            groups["docs"].append(file)
        elif lower.endswith((".toml", ".yaml", ".yml", ".json", ".ini", ".cfg", ".lock", ".xml")):
            groups["config"].append(file)
        elif path.suffix.lower() in code_suffixes:
            groups["code"].append(file)
        else:
            groups["other"].append(file)
    return groups


def group_files_by_area(files: Iterable[str]) -> dict[str, list[str]]:
    areas: dict[str, list[str]] = {}
    for file in files:
        path = Path(file)
        area = path.parts[0] if len(path.parts) > 1 else "root"
        areas.setdefault(area, []).append(file)
    return dict(sorted(areas.items()))


def title_from_changes(changes: ChangeSet, language: str) -> str:
    if changes.commits:
        first = changes.commits[0]
        match = CONVENTIONAL_COMMIT.match(first)
        if match:
            first = match.group("subject")
        if language == "zh":
            return f"本次发布：{first}"
        return f"What's changed: {first}"
    if language == "zh":
        return f"{changes.base} 到 {changes.head} 的发布更新"
    return f"Release update from {changes.base} to {changes.head}"


def _commit_buckets(changes: ChangeSet) -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = {}
    for commit in changes.parsed_commits:
        category = "Breaking Changes" if commit.breaking else COMMIT_CATEGORIES.get(commit.category, "Other Changes")
        message = commit.message
        match = CONVENTIONAL_COMMIT.match(message)
        if match:
            message = match.group("subject")
            if commit.scope:
                message = f"**{commit.scope}:** {message}"
        buckets.setdefault(category, []).append(message)
    return buckets


def generate_article(changes: ChangeSet, language: str) -> str:
    title = title_from_changes(changes, language)
    groups = classify_files(changes.changed_files)
    areas = group_files_by_area(changes.changed_files)
    commits = "\n".join(f"- {commit}" for commit in changes.commits) or "- No commits in this range"
    area_lines = "\n".join(
        f"- **{area}** ({len(files)}): " + ", ".join(f"`{file}`" for file in files[:8])
        for area, files in areas.items()
    ) or "- No changed files"
    if language == "zh":
        return f"""# {title}

## 本次更新

共包含 **{len(changes.commits)} 个提交**，涉及 **{len(changes.changed_files)} 个文件**（+{changes.insertions} / -{changes.deletions} 行）。建议版本升级：**{changes.suggested_bump}**。

## 按模块归类

{area_lines}

## 提交记录

{commits}

## 工程影响

- 实现代码：{len(groups["code"])} 个文件
- 测试：{len(groups["tests"])} 个文件
- 文档：{len(groups["docs"])} 个文件
- 配置：{len(groups["config"])} 个文件
- 破坏性变更：{"是，请检查迁移说明" if any(commit.breaking for commit in changes.parsed_commits) else "未从提交信息中识别到"}

## 发布前检查

- [ ] 测试和 CI 通过
- [ ] 已确认破坏性变更及迁移路径
- [ ] 用户可见文档和示例已更新
- [ ] 版本号、变更日志和发布产物已核对

## Git 变更统计

```text
{changes.diff or "No diff summary available"}
```
"""

    return f"""# {title}

## Release summary

**{len(changes.commits)} commits**, **{len(changes.changed_files)} files** changed (+{changes.insertions} / -{changes.deletions} lines). Suggested version bump: **{changes.suggested_bump}**.

## Changes by area

{area_lines}

## Commits

{commits}

## Engineering impact

- Implementation: {len(groups["code"])} files
- Tests: {len(groups["tests"])} files
- Documentation: {len(groups["docs"])} files
- Configuration: {len(groups["config"])} files
- Breaking changes: {"yes — review migration notes" if any(commit.breaking for commit in changes.parsed_commits) else "none detected from commit messages"}

## Release checklist

- [ ] Tests and CI pass
- [ ] Breaking changes and migration path are confirmed
- [ ] User-facing docs and examples are updated
- [ ] Version, changelog, and artifacts are verified

## Git diff summary

```text
{changes.diff or "No diff summary available"}
```
"""


def generate_release_notes(changes: ChangeSet, language: str, version: str) -> str:
    if language == "zh":
        heading = f"## {version}（待发布）"
        labels = {
            "Features": "新功能",
            "Fixes": "修复",
            "Performance": "性能优化",
            "Breaking Changes": "破坏性变更",
            "Documentation": "文档",
            "Maintenance": "维护",
            "Other Changes": "其他变更",
        }
    else:
        heading = f"## {version} — Unreleased"
        labels = {key: key for key in (
            "Features", "Fixes", "Performance", "Breaking Changes",
            "Documentation", "Maintenance", "Other Changes",
        )}
    sections = [heading]
    for category, messages in _commit_buckets(changes).items():
        sections.extend(
            ["", f"### {labels.get(category, category)}", ""]
        )
        sections.extend(f"- {message}" for message in messages)
    if len(sections) == 1:
        sections.extend(["", "- No commits in this range"])
    return "\n".join(sections) + "\n"


def generate_social(changes: ChangeSet, language: str) -> str:
    title = title_from_changes(changes, language)
    features = sum(commit.category == "feat" for commit in changes.parsed_commits)
    fixes = sum(commit.category == "fix" for commit in changes.parsed_commits)
    if language == "zh":
        return (
            f"{title}\n\n"
            f"这次更新包含 {features} 项新功能、{fixes} 项修复，涉及 "
            f"{len(changes.changed_files)} 个文件（+{changes.insertions} / -{changes.deletions} 行）。"
            f"建议版本升级：{changes.suggested_bump}。\n\n"
            "#开源 #开发工具 #更新日志\n"
        )
    return (
        f"{title}\n\n"
        f"{features} feature(s), {fixes} fix(es), {len(changes.changed_files)} files changed "
        f"(+{changes.insertions} / -{changes.deletions} lines). Suggested bump: {changes.suggested_bump}.\n\n"
        "#opensource #devtools #changelog\n"
    )


def generate_pull_request(changes: ChangeSet, language: str) -> str:
    buckets = _commit_buckets(changes)
    if language == "zh":
        sections = ["## 摘要", "", f"本次包含 {len(changes.commits)} 个提交，修改 {len(changes.changed_files)} 个文件。"]
        sections.extend(["", "## 主要变更", ""])
        for category, messages in buckets.items():
            sections.append(f"### {category}")
            sections.extend(f"- {message}" for message in messages)
            sections.append("")
        sections.extend([
            "## 验证", "",
            "- [ ] 已运行相关测试", "- [ ] 已检查 CI 结果", "",
            "## 风险与迁移", "",
            "- 破坏性变更：" + ("有，请补充迁移说明" if any(c.breaking for c in changes.parsed_commits) else "未检测到"),
            "- 建议版本升级：" + changes.suggested_bump,
        ])
    else:
        sections = ["## Summary", "", f"{len(changes.commits)} commits; {len(changes.changed_files)} files changed.", "", "## Changes", ""]
        for category, messages in buckets.items():
            sections.append(f"### {category}")
            sections.extend(f"- {message}" for message in messages)
            sections.append("")
        sections.extend([
            "## Verification", "", "- [ ] Relevant tests run", "- [ ] CI results checked", "",
            "## Risks and migration", "",
            "- Breaking changes: " + ("yes — add migration notes" if any(c.breaking for c in changes.parsed_commits) else "none detected"),
            "- Suggested version bump: " + changes.suggested_bump,
        ])
    return "\n".join(sections).rstrip() + "\n"


def changes_to_dict(changes: ChangeSet) -> dict:
    groups = classify_files(changes.changed_files)
    return {
        "base": changes.base,
        "head": changes.head,
        "commits": [asdict(commit) for commit in changes.parsed_commits],
        "changed_files": list(changes.changed_files),
        "file_groups": groups,
        "files_changed": len(changes.changed_files),
        "insertions": changes.insertions,
        "deletions": changes.deletions,
        "suggested_bump": changes.suggested_bump,
        "breaking_changes": [c.message for c in changes.parsed_commits if c.breaking],
    }


def write_outputs(
    changes: ChangeSet, out_dir: Path, language: str, version: str = "Unreleased"
) -> list[Path]:
    import json

    out_dir.mkdir(parents=True, exist_ok=True)
    outputs = {
        "article.md": generate_article(changes, language),
        "CHANGELOG.md": generate_release_notes(changes, language, version),
        "social.md": generate_social(changes, language),
        "pull_request.md": generate_pull_request(changes, language),
        "release.json": json.dumps(changes_to_dict(changes), ensure_ascii=False, indent=2) + "\n",
    }
    written = []
    for name, content in outputs.items():
        path = out_dir / name
        path.write_text(content, encoding="utf-8")
        written.append(path)
    return written
