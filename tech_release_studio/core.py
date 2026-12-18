"""Analyze a Git range and turn it into release-ready content.

Design notes
------------
* Commits are classified first by Conventional Commits, then by a Chinese
  conventional-commit grammar, and only then by a natural-language keyword
  heuristic. Real repositories -- especially Chinese ones -- rarely use
  ``feat:`` prefixes, so the heuristic path is what makes the tool useful on
  the histories it will actually meet.
* A ``Release vX.Y.Z:`` prefix is stripped before classification so the
  remainder ("add texcheck, new audit CLI") decides the category.
* When several keywords match, the *earliest* one wins: the leading verb of a
  commit subject usually carries the main intent ("Fix X and add Y" is a fix).
* Every classification is reported honestly: the raw subject is preserved and
  the Chinese output translates only the leading verb, never the technical
  terms.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Optional


CONVENTIONAL_COMMIT = re.compile(
    r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]+)\))?(?P<breaking>!)?:\s*(?P<subject>.+)$",
    re.IGNORECASE,
)

# Chinese conventional commits: "修复(core): ...", "新增：...", "优化 性能 ...".
CHINESE_COMMIT = re.compile(
    r"^(?P<type>新增|添加|增加|功能|特性|实现|修复|修正|解决|排查|纠错|优化|性能|加速|提速|"
    r"重构|整理|清理|拆分|简化|文档|说明|测试|用例|构建|打包|依赖|发布|升级|杂项|维护|提交|"
    r"破坏性变更|不兼容)"
    r"\s*(?:\((?P<scope>[^)）]+)\)|（(?P<scope_cjk>[^）]+)）)?\s*[：:]\s*(?P<subject>.+)$"
)

CHINESE_TYPE_MAP = {
    "新增": "feat",
    "添加": "feat",
    "增加": "feat",
    "功能": "feat",
    "特性": "feat",
    "实现": "feat",
    "修复": "fix",
    "修正": "fix",
    "解决": "fix",
    "排查": "fix",
    "纠错": "fix",
    "优化": "perf",
    "性能": "perf",
    "加速": "perf",
    "提速": "perf",
    "重构": "refactor",
    "整理": "refactor",
    "清理": "refactor",
    "拆分": "refactor",
    "简化": "refactor",
    "文档": "docs",
    "说明": "docs",
    "测试": "test",
    "用例": "test",
    "构建": "build",
    "打包": "build",
    "依赖": "build",
    "发布": "build",
    "升级": "build",
    "杂项": "chore",
    "维护": "chore",
    "提交": "chore",
    "破坏性变更": "chore",
    "不兼容": "chore",
}

# Chinese types that act as a release marker rather than a category: the
# remainder after them decides what the release actually contains.
CHINESE_RELEASE_TYPES = frozenset({"发布"})

COMMIT_CATEGORIES = {
    "feat": "Features",
    "fix": "Fixes",
    "perf": "Performance",
    "refactor": "Maintenance",
    "docs": "Documentation",
    "test": "Tests",
    "build": "Maintenance",
    "ci": "Maintenance",
    "chore": "Maintenance",
    "style": "Maintenance",
    "revert": "Maintenance",
}

# A release marker prefixes the real subject: "Release v0.2.0: add texcheck".
RELEASE_PREFIX = re.compile(
    r"^\s*(?P<head>(?:release|publish|发布|发版)\s*v?\d+(?:\.\d+)*)"
    r"\s*(?P<sep>[:：\-–—])\s*",
    re.IGNORECASE,
)

BREAKING_MARKERS = re.compile(
    r"(?:breaking\s+change|breaking\s*:\s|破坏性变更|不兼容|不向后兼容)",
    re.IGNORECASE,
)

# Natural-language fallbacks. Chinese has no word boundaries, so plain
# substrings are used; English entries are anchored with \b to avoid matching
# inside unrelated words ("add" in "address").
#
# GOVERNED_OBJECT_RULES handle the case where a generic action verb governs a
# specific object: "增加边界情况测试" is work on *tests*, not a new feature.
# These are checked before the general earliest-keyword scan.
GOVERNED_OBJECT_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?:增加|新增|添加|补充|追加|完善).{0,12}(?:测试|用例)"), "test"),
    (re.compile(r"(?:增加|新增|添加|补充|追加|完善).{0,12}(?:文档|说明)"), "docs"),
    (re.compile(r"(?:增加|新增|添加|更新|升级).{0,12}(?:依赖)"), "build"),
    (re.compile(r"(?:优化|提升|改进|加速).{0,12}(?:性能|速度)"), "perf"),
    (re.compile(r"(?:修复|修正|解决|排查).{0,8}(?:错误|问题|缺陷|bug)", re.I), "fix"),
    (re.compile(r"\b(?:add|added|adding|introduce|introducing)\b.{0,30}\btests?\b", re.I), "test"),
    (re.compile(r"\b(?:add|added|adding)\b.{0,30}\bdocs?\b", re.I), "docs"),
    (re.compile(r"\b(?:update|updated|updating|bump|bumped)\b.{0,30}\bdependenc", re.I), "build"),
    (re.compile(r"\b(?:fix|fixed|fixing|resolve|resolved)\b.{0,30}\bbugs?\b", re.I), "fix"),
)

ZH_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("新增", "feat"),
    ("添加", "feat"),
    ("增加", "feat"),
    ("引入", "feat"),
    ("加入", "feat"),
    ("启用", "feat"),
    ("支持", "feat"),
    ("实现", "feat"),
    ("修复", "fix"),
    ("修正", "fix"),
    ("解决", "fix"),
    ("排查", "fix"),
    ("纠错", "fix"),
    ("修补", "fix"),
    ("优化", "perf"),
    ("性能", "perf"),
    ("加速", "perf"),
    ("提速", "perf"),
    ("重构", "refactor"),
    ("整理", "refactor"),
    ("清理", "refactor"),
    ("拆分", "refactor"),
    ("简化", "refactor"),
    ("文档", "docs"),
    ("说明", "docs"),
    ("注释", "docs"),
    ("测试", "test"),
    ("用例", "test"),
    ("构建", "build"),
    ("打包", "build"),
    ("依赖", "build"),
    ("流水线", "build"),
    ("持续集成", "build"),
    ("发布", "build"),
    ("升级", "build"),
    ("版本", "build"),
    ("合并", "chore"),
    ("回滚", "chore"),
    ("维护", "chore"),
)

EN_KEYWORDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\badd(?:s|ed|ing)?\b", re.I), "feat"),
    (re.compile(r"\bimplement(?:s|ed|ing)?\b", re.I), "feat"),
    (re.compile(r"\bintroduc(?:e|es|ed|ing)\b", re.I), "feat"),
    (re.compile(r"\bsupport(?:s|ed|ing)?\b", re.I), "feat"),
    (re.compile(r"\bcreat(?:e|es|ed|ing)\b", re.I), "feat"),
    (re.compile(r"\benabl(?:e|es|ing)\b", re.I), "feat"),
    (re.compile(r"\bfix(?:es|ed|ing)?\b", re.I), "fix"),
    (re.compile(r"\bresolv(?:e|es|ed|ing)\b", re.I), "fix"),
    (re.compile(r"\bcorrect(?:s|ed|ing)?\b", re.I), "fix"),
    (re.compile(r"\bhandl(?:e|es|ing)\b", re.I), "fix"),
    (re.compile(r"\bbug\b", re.I), "fix"),
    (re.compile(r"\bpatch(?:es|ed|ing)?\b", re.I), "fix"),
    (re.compile(r"\boptimi[sz](?:e|es|ed|ing)\b", re.I), "perf"),
    (re.compile(r"\bperformance\b", re.I), "perf"),
    (re.compile(r"\bspeed\s*up\b", re.I), "perf"),
    (re.compile(r"\bfaster\b", re.I), "perf"),
    (re.compile(r"\brefactor(?:s|ed|ing)?\b", re.I), "refactor"),
    (re.compile(r"\bclean\s*up\b", re.I), "refactor"),
    (re.compile(r"\bsimplif(?:y|ies|ied)\b", re.I), "refactor"),
    (re.compile(r"\brestructure(?:s|d)?\b", re.I), "refactor"),
    (re.compile(r"\bdocument(?:s|ed|ing)?\b", re.I), "docs"),
    (re.compile(r"\bdocs?\b", re.I), "docs"),
    (re.compile(r"\breadme\b", re.I), "docs"),
    (re.compile(r"\bpolish(?:es|ed|ing)?\b", re.I), "docs"),
    (re.compile(r"\btest(?:s|ed|ing)?\b", re.I), "test"),
    (re.compile(r"\bcoverage\b", re.I), "test"),
    (re.compile(r"\bbuild(?:s|ing)?\b", re.I), "build"),
    (re.compile(r"\bdependenc(?:y|ies)\b", re.I), "build"),
    (re.compile(r"\bbump(?:s|ed|ing)?\b", re.I), "build"),
    (re.compile(r"\breleas(?:e|es|ed|ing)\b", re.I), "build"),
    (re.compile(r"\bpublish(?:es|ed|ing)?\b", re.I), "build"),
    (re.compile(r"\bci\b", re.I), "build"),
    (re.compile(r"\bworkflow(?:s)?\b", re.I), "build"),
    (re.compile(r"\bpipeline(?:s)?\b", re.I), "build"),
    (re.compile(r"\bmerg(?:e|es|ed|ing)\b", re.I), "chore"),
    (re.compile(r"\brevert(?:s|ed|ing)?\b", re.I), "chore"),
    (re.compile(r"\bchore\b", re.I), "chore"),
)

# Leading-verb translation for Chinese output. Only the verb is translated;
# the technical remainder is kept verbatim so identifiers stay searchable.
LEADING_VERB_ZH: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^add(?:s|ed|ing)?\b", re.I), "新增"),
    (re.compile(r"^implement(?:s|ed|ing)?\b", re.I), "实现"),
    (re.compile(r"^introduc(?:e|es|ed|ing)\b", re.I), "引入"),
    (re.compile(r"^support(?:s|ed|ing)?\b", re.I), "支持"),
    (re.compile(r"^creat(?:e|es|ed|ing)\b", re.I), "创建"),
    (re.compile(r"^enabl(?:e|es|ing)\b", re.I), "启用"),
    (re.compile(r"^fix(?:es|ed|ing)?\b", re.I), "修复"),
    (re.compile(r"^resolv(?:e|es|ed|ing)\b", re.I), "解决"),
    (re.compile(r"^correct(?:s|ed|ing)?\b", re.I), "修正"),
    (re.compile(r"^handl(?:e|es|ing)\b", re.I), "处理"),
    (re.compile(r"^improv(?:e|es|ed|ing)\b", re.I), "改进"),
    (re.compile(r"^optimi[sz](?:e|es|ed|ing)\b", re.I), "优化"),
    (re.compile(r"^speed\s*up\b", re.I), "加速"),
    (re.compile(r"^refactor(?:s|ed|ing)?\b", re.I), "重构"),
    (re.compile(r"^clean\s*up\b", re.I), "清理"),
    (re.compile(r"^simplif(?:y|ies|ied)\b", re.I), "简化"),
    (re.compile(r"^split(?:s|ting)?\b", re.I), "拆分"),
    (re.compile(r"^mov(?:e|es|ed|ing)\b", re.I), "迁移"),
    (re.compile(r"^renam(?:e|es|ed|ing)\b", re.I), "重命名"),
    (re.compile(r"^remov(?:e|es|ed|ing)\b", re.I), "移除"),
    (re.compile(r"^delet(?:e|es|ed|ing)\b", re.I), "删除"),
    (re.compile(r"^drop(?:s|ped|ping)?\b", re.I), "移除"),
    (re.compile(r"^updat(?:e|es|ed|ing)\b", re.I), "更新"),
    (re.compile(r"^bump(?:s|ed|ing)?\b", re.I), "升级"),
    (re.compile(r"^document(?:s|ed|ing)?\b", re.I), "补充文档"),
    (re.compile(r"^polish(?:es|ed|ing)?\b", re.I), "完善"),
    (re.compile(r"^test(?:s|ed|ing)?\b", re.I), "测试"),
    (re.compile(r"^build(?:s|ing)?\b", re.I), "构建"),
    (re.compile(r"^depend(?:s|ency)?\b", re.I), "更新依赖"),
    (re.compile(r"^releas(?:e|es|ed|ing)\b", re.I), "发布"),
    (re.compile(r"^publish(?:es|ed|ing)?\b", re.I), "发布"),
    (re.compile(r"^us(?:e|es|ed|ing)\b", re.I), "改用"),
    (re.compile(r"^allow(?:s|ed|ing)?\b", re.I), "允许"),
    (re.compile(r"^merg(?:e|es|ed|ing)\b", re.I), "合并"),
    (re.compile(r"^revert(?:s|ed|ing)?\b", re.I), "回滚"),
)

CATEGORY_LABELS_ZH = {
    "Features": "新功能",
    "Fixes": "修复",
    "Performance": "性能优化",
    "Breaking Changes": "破坏性变更",
    "Documentation": "文档",
    "Tests": "测试",
    "Maintenance": "维护",
    "Other Changes": "其他变更",
}

CATEGORY_LABELS_EN = {
    "Features": "Features",
    "Fixes": "Fixes",
    "Performance": "Performance",
    "Breaking Changes": "Breaking Changes",
    "Documentation": "Documentation",
    "Tests": "Tests",
    "Maintenance": "Maintenance",
    "Other Changes": "Other Changes",
}


@dataclass(frozen=True)
class Commit:
    message: str
    subject: str
    category: str
    scope: Optional[str]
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
    current_version: Optional[str] = None

    @property
    def parsed_commits(self) -> tuple[Commit, ...]:
        parsed = []
        for index, message in enumerate(self.commits):
            body = self.commit_bodies[index] if index < len(self.commit_bodies) else ""
            subject, scope, category = _parse_subject(message)
            breaking = bool(
                re.search(r"^BREAKING CHANGE:", body, re.MULTILINE | re.IGNORECASE)
            ) or bool(BREAKING_MARKERS.search(message))
            parsed.append(
                Commit(
                    message=message,
                    subject=subject,
                    category=category,
                    scope=scope,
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

    @property
    def suggested_version(self) -> Optional[str]:
        """Target version implied by the current version plus the suggested bump."""
        if not self.current_version:
            return None
        return bump_version(self.current_version, self.suggested_bump)


def _parse_subject(message: str) -> tuple[str, Optional[str], str]:
    """Return ``(subject, scope, category)`` for one commit message."""
    text = message.strip()

    # 1. Conventional Commits (English).
    match = CONVENTIONAL_COMMIT.match(text)
    if match:
        category = match.group("type").lower()
        subject = match.group("subject").strip()
        scope = match.group("scope")
        if category in COMMIT_CATEGORIES:
            return _strip_release_prefix(subject, scope, category)
        # Unknown type ("wip: ..."): fall through to the heuristic on the subject.
        subject, scope, category = _strip_release_prefix(subject, scope, "")
        return subject, scope, category or _heuristic_category(subject)

    # 2. Chinese conventional commits ("修复(core): ...").
    match = CHINESE_COMMIT.match(text)
    if match:
        type_word = match.group("type")
        scope = match.group("scope") or match.group("scope_cjk")
        subject = match.group("subject").strip()
        if type_word in CHINESE_RELEASE_TYPES:
            # "发布 v0.3.0：修复引用编号错位" -- the remainder decides.
            if subject:
                return subject, scope, _heuristic_category(subject)
            return subject, scope, "build"
        category = CHINESE_TYPE_MAP.get(type_word, "")
        return _strip_release_prefix(subject, scope, category)

    # 3. Natural language.
    subject, scope, category = _strip_release_prefix(text, None, "")
    return subject, scope, category or _heuristic_category(subject)


def _strip_release_prefix(
    subject: str, scope: Optional[str], category: str
) -> tuple[str, Optional[str], str]:
    """Drop a leading ``Release vX.Y.Z:`` marker and classify the remainder."""
    match = RELEASE_PREFIX.match(subject)
    if not match:
        return subject, scope, category
    remainder = subject[match.end():].strip()
    if not remainder:
        # A bare release marker carries no feature signal on its own.
        return subject, scope, category or "build"
    return remainder, scope, _heuristic_category(remainder)


def _heuristic_category(subject: str) -> str:
    """Classify a natural-language subject by the earliest matching keyword."""
    if not subject:
        return "other"

    # A governed object ("增加边界情况测试") decides the category before the
    # generic earliest-keyword scan, which would otherwise pick the verb.
    for pattern, category in GOVERNED_OBJECT_RULES:
        if pattern.search(subject):
            return category

    best_position = len(subject) + 1
    best_category = "other"

    for keyword, category in ZH_KEYWORDS:
        position = subject.find(keyword)
        if position != -1 and position < best_position:
            best_position = position
            best_category = category

    for pattern, category in EN_KEYWORDS:
        match = pattern.search(subject)
        if match and match.start() < best_position:
            best_position = match.start()
            best_category = category

    return best_category


def translate_subject(subject: str, language: str) -> str:
    """Translate the leading verb of a subject into Chinese.

    Only the verb is translated -- the technical remainder is preserved
    verbatim so identifiers, file names and version strings stay searchable.
    """
    if language != "zh" or not subject:
        return subject

    match = RELEASE_PREFIX.match(subject)
    if match:
        head = re.sub(
            r"^(release|publish|发布|发版)", "发布", match.group("head"), flags=re.IGNORECASE
        )
        rest = subject[match.end():].strip()
        if not rest:
            return head
        return f"{head}：{translate_subject(rest, language)}"

    for pattern, chinese in LEADING_VERB_ZH:
        found = pattern.match(subject)
        if found:
            return chinese + subject[found.end():]

    return subject


def git(*args: str, cwd: Optional[Path] = None) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def collect_changes(
    base: str,
    head: str,
    repo: Optional[Path] = None,
    current_version: Optional[str] = None,
) -> ChangeSet:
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
        parts = line.split("\t", 2)
        if len(parts) < 2:
            continue
        added, removed = parts[0], parts[1]
        if added.isdigit():
            insertions += int(added)
        if removed.isdigit():
            deletions += int(removed)

    if current_version is None:
        current_version = detect_current_version(base, repo)

    return ChangeSet(
        base=base,
        head=head,
        commits=tuple(commits),
        changed_files=changed_files,
        diff=diff,
        commit_bodies=tuple(bodies),
        insertions=insertions,
        deletions=deletions,
        current_version=current_version,
    )


def detect_current_version(base: str, repo: Optional[Path] = None) -> Optional[str]:
    """Best-effort detection of the version the range would be released from.

    Looks at the repository's ``pyproject.toml`` first (both a static
    ``version = "..."`` field and a dynamic ``version = {attr = "..."}``
    declaration), then falls back to the closest Git tag reachable from *base*.
    """
    if repo:
        pyproject = repo / "pyproject.toml"
        if pyproject.is_file():
            text = pyproject.read_text(encoding="utf-8", errors="replace")
            found = re.search(
                r"^\s*version\s*=\s*[\"']([^\"']+)[\"']", text, re.MULTILINE
            )
            if found:
                return found.group(1)

            # Dynamic version: version = {attr = "package.__version__"}
            dynamic = re.search(
                r"^\s*version\s*=\s*\{[^}]*attr\s*=\s*[\"']([^\"']+)[\"']",
                text,
                re.MULTILINE,
            )
            if dynamic:
                resolved = _resolve_attr(dynamic.group(1), repo)
                if resolved:
                    return resolved

    for args in (
        ["describe", "--tags", "--abbrev=0", base],
        ["describe", "--tags", "--abbrev=0"],
    ):
        try:
            tag = git(*args, cwd=repo)
        except (subprocess.CalledProcessError, FileNotFoundError):
            continue
        if tag:
            return tag.lstrip("vV") or tag
    return None


def _resolve_attr(dotted: str, repo: Path) -> Optional[str]:
    """Resolve ``package.__version__`` to its literal value inside *repo*."""
    module_path, _, attribute = dotted.rpartition(".")
    if not module_path:
        return None
    candidates = [repo / Path(*module_path.split(".")).with_suffix(".py")]
    candidates.append(repo / Path(*module_path.split(".")) / "__init__.py")
    for candidate in candidates:
        if not candidate.is_file():
            continue
        found = re.search(
            rf"^\s*{re.escape(attribute)}\s*=\s*[\"']([^\"']+)[\"']",
            candidate.read_text(encoding="utf-8", errors="replace"),
            re.MULTILINE,
        )
        if found:
            return found.group(1)
    return None


def bump_version(current: str, bump: str) -> Optional[str]:
    """Apply a SemVer bump to *current*, preserving a leading ``v``."""
    match = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", current.strip())
    if not match:
        return None
    major, minor, patch = (int(part) for part in match.groups())
    if bump == "major":
        major, minor, patch = major + 1, 0, 0
    elif bump == "minor":
        minor, patch = minor + 1, 0
    elif bump == "patch":
        patch += 1
    else:
        return None
    prefix = "v" if current.strip().startswith("v") else ""
    return f"{prefix}{major}.{minor}.{patch}"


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
        first = changes.parsed_commits[0].subject if changes.parsed_commits else changes.commits[0]
        first = translate_subject(first, language)
        if language == "zh":
            return f"本次发布：{first}"
        return f"What's changed: {first}"
    if language == "zh":
        return f"{changes.base} 到 {changes.head} 的发布更新"
    return f"Release update from {changes.base} to {changes.head}"


def _commit_buckets(changes: ChangeSet, language: str = "en") -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = {}
    for commit in changes.parsed_commits:
        category = (
            "Breaking Changes"
            if commit.breaking
            else COMMIT_CATEGORIES.get(commit.category, "Other Changes")
        )
        message = translate_subject(commit.subject, language)
        if commit.scope:
            message = f"**{commit.scope}:** {message}"
        buckets.setdefault(category, []).append(message)
    return buckets


def _commit_lines(changes: ChangeSet, language: str) -> str:
    lines = []
    for commit in changes.parsed_commits:
        subject = translate_subject(commit.subject, language)
        if commit.scope:
            subject = f"{commit.scope}: {subject}"
        lines.append(f"- {subject}")
    return "\n".join(lines) or "- No commits in this range"


def _version_hint(changes: ChangeSet, language: str) -> str:
    """Human-readable current -> suggested version, when both are known."""
    suggested = changes.suggested_version
    if not suggested or not changes.current_version:
        return ""
    arrow = "→"
    if language == "zh":
        return f"（{changes.current_version} {arrow} {suggested}）"
    return f" ({changes.current_version} {arrow} {suggested})"


def generate_article(changes: ChangeSet, language: str) -> str:
    title = title_from_changes(changes, language)
    groups = classify_files(changes.changed_files)
    areas = group_files_by_area(changes.changed_files)
    commits = _commit_lines(changes, language)
    area_lines = "\n".join(
        f"- **{area}** ({len(files)}): " + ", ".join(f"`{file}`" for file in files[:8])
        for area, files in areas.items()
    ) or "- No changed files"
    hint = _version_hint(changes, language)
    if language == "zh":
        return f"""# {title}

## 本次更新

共包含 **{len(changes.commits)} 个提交**，涉及 **{len(changes.changed_files)} 个文件**（+{changes.insertions} / -{changes.deletions} 行）。建议版本升级：**{changes.suggested_bump}**{hint}。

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

**{len(changes.commits)} commits**, **{len(changes.changed_files)} files** changed (+{changes.insertions} / -{changes.deletions} lines). Suggested version bump: **{changes.suggested_bump}**{hint}.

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
        labels = CATEGORY_LABELS_ZH
    else:
        heading = f"## {version} — Unreleased"
        labels = CATEGORY_LABELS_EN
    sections = [heading]
    for category, messages in _commit_buckets(changes, language).items():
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
    hint = _version_hint(changes, language)
    if language == "zh":
        return (
            f"{title}\n\n"
            f"这次更新包含 {features} 项新功能、{fixes} 项修复，涉及 "
            f"{len(changes.changed_files)} 个文件（+{changes.insertions} / -{changes.deletions} 行）。"
            f"建议版本升级：{changes.suggested_bump}{hint}。\n\n"
            "#开源 #开发工具 #更新日志\n"
        )
    return (
        f"{title}\n\n"
        f"{features} feature(s), {fixes} fix(es), {len(changes.changed_files)} files changed "
        f"(+{changes.insertions} / -{changes.deletions} lines). Suggested bump: "
        f"{changes.suggested_bump}{hint}.\n\n"
        "#opensource #devtools #changelog\n"
    )


def generate_pull_request(changes: ChangeSet, language: str) -> str:
    buckets = _commit_buckets(changes, language)
    labels = CATEGORY_LABELS_ZH if language == "zh" else CATEGORY_LABELS_EN
    if language == "zh":
        sections = ["## 摘要", "", f"本次包含 {len(changes.commits)} 个提交，修改 {len(changes.changed_files)} 个文件。"]
        sections.extend(["", "## 主要变更", ""])
        for category, messages in buckets.items():
            sections.append(f"### {labels.get(category, category)}")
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
            sections.append(f"### {labels.get(category, category)}")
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
        "current_version": changes.current_version,
        "suggested_version": changes.suggested_version,
        "breaking_changes": [c.message for c in changes.parsed_commits if c.breaking],
    }


def write_outputs(
    changes: ChangeSet, out_dir: Path, language: str, version: str = "Unreleased"
) -> list[Path]:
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
