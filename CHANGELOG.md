# Changelog

## 0.3.1

- Widen the governed-object window from six to twelve characters, so a verb and its object are still paired when a qualifier sits between them: `增加折扣计算的单元测试用例` is classified as a test change instead of a feature.
- Give test-only commits their own changelog section instead of filing them under maintenance work, matching how documentation changes are already handled.

## 0.3.0

- Classify commits that do not follow Conventional Commits: Chinese conventional commits (`修复(core): ...`) and plain-language subjects (`Fix edge cases in floatcheck`, `修复浮体检查的罗马数字解析`) are now categorized instead of falling into "Other Changes".
- Strip a leading `Release vX.Y.Z:` / `发布 vX.Y.Z：` marker before classifying, so the remainder decides the category.
- Resolve the governed object when a generic verb governs a specific one: `增加边界情况测试` is classified as a test change rather than a feature.
- Detect breaking changes from natural-language wording (`破坏性变更`, `不兼容`, `breaking change`).
- Report the implied target version (`0.2.0` → `0.3.0`) alongside the suggested bump, with the current version auto-detected from `pyproject.toml` (static or dynamic) or the closest Git tag; override with `--current-version`.
- Translate Chinese output fully: section headers are localized and the leading verb of each subject is translated, while technical terms are preserved verbatim.
- Fix Python 3.9 compatibility: postponed annotation evaluation so PEP 604 unions no longer raise `TypeError` at import time.
- Make the package version single-sourced: `pyproject.toml` now reads `tech_release_studio.__version__`, removing the mismatch between packaging metadata and the package.
- Add `trs --version` and rename the changelog heading flag to `--release-version` (`--version` kept as an alias).

## 0.2.0

- Add `analyze` command with text and JSON output.
- Suggest semantic version bumps from Conventional Commit messages.
- Detect breaking changes from `!` markers and `BREAKING CHANGE:` footers.
- Generate categorized release notes, a PR description, a technical overview, social copy, and a JSON report.
- Report changed-file groups, change areas, and insertion/deletion counts.
- Support analyzing a Git repository outside the current working directory.

## 0.1.0

- Initial Git-based release content generator.
