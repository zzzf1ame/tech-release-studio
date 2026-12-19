import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tech_release_studio.core import (
    ChangeSet,
    bump_version,
    changes_to_dict,
    detect_current_version,
    generate_article,
    generate_pull_request,
    generate_release_notes,
    translate_subject,
    write_outputs,
)


class ChangeSetTests(unittest.TestCase):
    def setUp(self):
        self.changes = ChangeSet(
            base="v1",
            head="v2",
            commits=(
                "feat(cli): add JSON output",
                "fix: handle empty commit range",
                "refactor!: change config format",
            ),
            changed_files=("src/app.py", "tests/test_app.py", "README.md"),
            diff=" 3 files changed, 42 insertions(+)",
            commit_bodies=("", "", "BREAKING CHANGE: config key renamed"),
            insertions=42,
            deletions=3,
        )

    def test_analysis_identifies_semver_and_breaking_changes(self):
        report = changes_to_dict(self.changes)
        self.assertEqual(report["suggested_bump"], "major")
        self.assertEqual(len(report["breaking_changes"]), 1)
        self.assertEqual(report["file_groups"]["tests"], ["tests/test_app.py"])

    def test_release_notes_group_conventional_commits(self):
        notes = generate_release_notes(self.changes, "en", "v2.0.0")
        self.assertIn("### Breaking Changes", notes)
        self.assertIn("### Features", notes)
        self.assertIn("**cli:** add JSON output", notes)

    def test_pr_and_article_include_actionable_impact(self):
        article = generate_article(self.changes, "zh")
        pull_request = generate_pull_request(self.changes, "zh")
        self.assertIn("建议版本升级：**major**", article)
        self.assertIn("破坏性变更：有", pull_request)

    def test_writes_five_outputs_with_valid_json(self):
        with tempfile.TemporaryDirectory() as directory:
            written = write_outputs(self.changes, Path(directory), "en", "v2.0.0")
            self.assertEqual({path.name for path in written}, {
                "article.md",
                "CHANGELOG.md",
                "social.md",
                "pull_request.md",
                "release.json",
            })
            data = json.loads((Path(directory) / "release.json").read_text(encoding="utf-8"))
            self.assertEqual(data["suggested_bump"], "major")

    def test_collect_changes_reads_real_git_history_and_diff(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
            (repo / "app.py").write_text("print('before')\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "app.py"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm", "chore: initial"], check=True)
            base = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            (repo / "app.py").write_text("print('after')\n", encoding="utf-8")
            subprocess.run(
                [
                    "git", "-C", str(repo), "commit", "-qam", "fix: update output",
                    "-m", "BREAKING CHANGE: output format changed",
                ],
                check=True,
            )

            from tech_release_studio.core import collect_changes
            changes = collect_changes(base, "HEAD", repo=repo)

            self.assertEqual(changes.commits, ("fix: update output",))
            self.assertEqual(changes.changed_files, ("app.py",))
            self.assertEqual(changes.suggested_bump, "major")
            self.assertIn("BREAKING CHANGE:", changes.commit_bodies[0])
            self.assertEqual(changes.insertions, 1)
            self.assertEqual(changes.deletions, 1)


class HeuristicClassificationTests(unittest.TestCase):
    """Non-Conventional-Commit histories must still be classified."""

    def _category(self, message):
        changes = ChangeSet(
            base="a",
            head="b",
            commits=(message,),
            changed_files=(),
            diff="",
        )
        return changes.parsed_commits[0].category

    def test_chinese_natural_language_is_classified(self):
        self.assertEqual(self._category("修复浮体检查的罗马数字解析"), "fix")
        self.assertEqual(self._category("新增 DataCite 兜底通道"), "feat")
        self.assertEqual(self._category("优化索引构建性能"), "perf")
        self.assertEqual(self._category("重构配置解析逻辑"), "refactor")
        self.assertEqual(self._category("补充 README 使用说明"), "docs")
        self.assertEqual(self._category("增加边界情况测试"), "test")
        self.assertEqual(self._category("升级构建依赖版本"), "build")

    def test_english_natural_language_is_classified(self):
        self.assertEqual(self._category("Fix edge cases in floatcheck"), "fix")
        self.assertEqual(self._category("Add DataCite fallback"), "feat")
        self.assertEqual(self._category("Optimize index building"), "perf")
        self.assertEqual(self._category("Polish README wording"), "docs")
        self.assertEqual(self._category("Update dependencies"), "build")

    def test_earliest_keyword_wins(self):
        # "Fix" comes first, so this is a fix even though "add" also appears.
        self.assertEqual(self._category("Fix refcheck bugs and add fallback"), "fix")

    def test_release_prefix_is_stripped_before_classification(self):
        self.assertEqual(self._category("Release v0.2.0: add texcheck support"), "feat")
        self.assertEqual(self._category("发布 v0.3.0：修复引用编号错位"), "fix")

    def test_bare_release_marker_is_maintenance(self):
        self.assertEqual(self._category("Release v0.2.0"), "build")
        self.assertEqual(self._category("发布 v0.3.0"), "build")

    def test_governed_object_beats_generic_verb(self):
        self.assertEqual(self._category("增加边界情况测试"), "test")
        self.assertEqual(self._category("Add boundary case tests"), "test")
        self.assertEqual(self._category("补充 README 文档"), "docs")

    def test_governed_object_reaches_across_a_longer_phrase(self):
        # "增加" 距 "测试" 隔了 7 个字，窄窗口会漏判成 feat
        self.assertEqual(self._category("增加折扣计算的单元测试用例"), "test")
        self.assertEqual(self._category("新增积分计算的边界测试用例"), "test")
        self.assertEqual(self._category("补充接口调用说明文档"), "docs")
        # 放宽窗口不得误伤普通新功能
        self.assertEqual(self._category("新增购物车折扣计算功能"), "feat")
        self.assertEqual(self._category("新增批量预留库存接口"), "feat")

    def test_ci_and_publishing_are_build_category(self):
        self.assertEqual(self._category("Update CI Python matrix to 3.11-3.13"), "build")
        self.assertEqual(self._category("Prepare trusted PyPI publishing"), "build")
        self.assertEqual(self._category("更新流水线配置"), "build")

    def test_unknown_conventional_type_falls_back_to_heuristic(self):
        self.assertEqual(self._category("wip: 修复浮体检查"), "fix")

    def test_chinese_conventional_prefix_is_understood(self):
        self.assertEqual(self._category("修复(core): 解析空引用"), "fix")
        self.assertEqual(self._category("新增：支持 DataCite"), "feat")

    def test_breaking_change_detected_in_natural_language(self):
        changes = ChangeSet(
            base="a",
            head="b",
            commits=("破坏性变更：配置格式调整",),
            changed_files=(),
            diff="",
        )
        self.assertTrue(changes.parsed_commits[0].breaking)
        self.assertEqual(changes.suggested_bump, "major")

    def test_incompatible_wording_is_breaking(self):
        changes = ChangeSet(
            base="a",
            head="b",
            commits=("不兼容：移除旧参数",),
            changed_files=(),
            diff="",
        )
        self.assertTrue(changes.parsed_commits[0].breaking)
        self.assertEqual(changes.suggested_bump, "major")

    def test_suggested_bump_reflects_classified_commits(self):
        changes = ChangeSet(
            base="a",
            head="b",
            commits=("Polish README", "新增审计子命令"),
            changed_files=(),
            diff="",
        )
        self.assertEqual(changes.suggested_bump, "minor")


class TranslationTests(unittest.TestCase):
    def test_leading_verb_translated_technical_terms_preserved(self):
        self.assertEqual(
            translate_subject("Fix floatcheck Roman numeral parsing", "zh"),
            "修复 floatcheck Roman numeral parsing",
        )
        self.assertEqual(
            translate_subject("Add DataCite fallback", "zh"),
            "新增 DataCite fallback",
        )

    def test_release_prefix_translated(self):
        self.assertEqual(
            translate_subject("Release v0.2.0: add texcheck", "zh"),
            "发布 v0.2.0：新增 texcheck",
        )

    def test_chinese_subject_left_intact(self):
        self.assertEqual(
            translate_subject("修复浮体检查", "zh"),
            "修复浮体检查",
        )

    def test_english_output_unchanged(self):
        self.assertEqual(
            translate_subject("Add DataCite fallback", "en"),
            "Add DataCite fallback",
        )

    def test_chinese_pull_request_uses_chinese_category_headers(self):
        changes = ChangeSet(
            base="a",
            head="b",
            commits=("新增审计子命令", "修复引用编号错位"),
            changed_files=(),
            diff="",
        )
        pull_request = generate_pull_request(changes, "zh")
        self.assertIn("### 新功能", pull_request)
        self.assertIn("### 修复", pull_request)
        self.assertNotIn("### Features", pull_request)

    def test_chinese_changelog_translates_commit_subjects(self):
        changes = ChangeSet(
            base="a",
            head="b",
            commits=("Add DataCite fallback",),
            changed_files=(),
            diff="",
        )
        notes = generate_release_notes(changes, "zh", "v0.3.0")
        self.assertIn("新增 DataCite fallback", notes)
        self.assertIn("### 新功能", notes)

    def test_test_commits_get_their_own_changelog_section(self):
        changes = ChangeSet(
            base="a",
            head="b",
            commits=("增加折扣计算的单元测试用例", "新增购物车折扣计算功能"),
            changed_files=(),
            diff="",
        )
        notes = generate_release_notes(changes, "zh", "v0.5.0")
        self.assertIn("### 测试", notes)
        self.assertIn("### 新功能", notes)
        # a test commit must not be filed under maintenance
        self.assertNotIn("### 维护", notes)


class VersionTests(unittest.TestCase):
    def test_bump_version_applies_semver(self):
        self.assertEqual(bump_version("0.2.0", "minor"), "0.3.0")
        self.assertEqual(bump_version("0.2.0", "major"), "1.0.0")
        self.assertEqual(bump_version("0.2.0", "patch"), "0.2.1")
        self.assertEqual(bump_version("v1.4.2", "minor"), "v1.5.0")
        self.assertIsNone(bump_version("0.2.0", "none"))

    def test_suggested_version_combines_current_version_and_bump(self):
        changes = ChangeSet(
            base="a",
            head="b",
            commits=("新增审计子命令",),
            changed_files=(),
            diff="",
            current_version="0.2.0",
        )
        self.assertEqual(changes.suggested_bump, "minor")
        self.assertEqual(changes.suggested_version, "0.3.0")

    def test_suggested_version_absent_without_current_version(self):
        changes = ChangeSet(
            base="a",
            head="b",
            commits=("新增审计子命令",),
            changed_files=(),
            diff="",
        )
        self.assertIsNone(changes.suggested_version)

    def test_detect_current_version_reads_pyproject(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            (repo / "pyproject.toml").write_text(
                '[project]\nname = "demo"\nversion = "1.2.3"\n', encoding="utf-8"
            )
            self.assertEqual(detect_current_version("HEAD", repo=repo), "1.2.3")

    def test_detect_current_version_resolves_dynamic_attr(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            package = repo / "demo_pkg"
            package.mkdir()
            (package / "__init__.py").write_text(
                '__version__ = "2.4.6"\n', encoding="utf-8"
            )
            (repo / "pyproject.toml").write_text(
                "[project]\nname = \"demo\"\ndynamic = [\"version\"]\n\n"
                "[tool.setuptools.dynamic]\n"
                'version = {attr = "demo_pkg.__version__"}\n',
                encoding="utf-8",
            )
            self.assertEqual(detect_current_version("HEAD", repo=repo), "2.4.6")

    def test_version_is_consistent_across_package_metadata(self):
        import tech_release_studio

        pyproject = (
            Path(__file__).resolve().parent.parent / "pyproject.toml"
        ).read_text(encoding="utf-8")
        self.assertNotIn('version = "', pyproject.split("[tool.setuptools.dynamic]")[0])
        self.assertIn(
            'version = {attr = "tech_release_studio.__version__"}', pyproject
        )
        self.assertEqual(tech_release_studio.__version__, "0.3.1")


class Python39CompatibilityTests(unittest.TestCase):
    def test_sources_declare_python39_support(self):
        root = Path(__file__).resolve().parent.parent
        pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('requires-python = ">=3.9"', pyproject)

    def test_annotations_are_postponed_for_pep604(self):
        # PEP 604 unions ("str | None") evaluate at runtime on 3.9 and raise
        # TypeError unless annotations are postponed.
        root = Path(__file__).resolve().parent.parent
        for name in ("core.py", "cli.py"):
            source = (root / "tech_release_studio" / name).read_text(encoding="utf-8")
            self.assertIn(
                "from __future__ import annotations",
                source,
                f"{name} must postpone annotation evaluation for Python 3.9",
            )


class EnglishPatternCaseTests(unittest.TestCase):
    """Every English pattern must match regardless of subject capitalization.

    Commit subjects usually start with a capital letter, so a pattern without
    IGNORECASE would silently never fire.
    """

    def test_all_english_patterns_are_case_insensitive(self):
        from tech_release_studio import core

        groups = (
            core.GOVERNED_OBJECT_RULES,
            core.EN_KEYWORDS,
            core.LEADING_VERB_ZH,
        )
        for group in groups:
            for pattern, _ in group:
                if not pattern.pattern.isascii():
                    continue
                self.assertEqual(
                    pattern.flags & re.IGNORECASE,
                    re.IGNORECASE,
                    f"pattern must be case-insensitive: {pattern.pattern}",
                )

    def test_capitalized_subject_matches_its_lowercase_form(self):
        """A capitalized subject must behave exactly like its lowercase form."""
        from tech_release_studio import core

        samples = (
            "Add DataCite fallback",
            "Fix edge cases in floatcheck",
            "Update dependencies",
            "Polish README wording",
            "Optimize index building",
            "Add boundary case tests",
        )
        for sample in samples:
            original = core._heuristic_category(sample)
            lowered = core._heuristic_category(sample.lower())
            self.assertEqual(
                original, lowered, f"case changed the result for {sample!r}"
            )

    def test_capitalized_subject_is_classified(self):
        changes = ChangeSet(
            base="a",
            head="b",
            commits=("Add DataCite fallback",),
            changed_files=(),
            diff="",
        )
        self.assertEqual(changes.parsed_commits[0].category, "feat")


if __name__ == "__main__":
    unittest.main()
