# Tech Release Studio

[![PyPI](https://img.shields.io/pypi/v/tech-release-studio)](https://pypi.org/project/tech-release-studio/)
[![CI](https://github.com/zzzf1ame/tech-release-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/zzzf1ame/tech-release-studio/actions/workflows/ci.yml)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/zzzf1ame/tech-release-studio)](https://github.com/zzzf1ame/tech-release-studio/releases)

Turn a Git range into a useful, structured release kit — not just a list of commit messages.

Tech Release Studio runs locally, reads your Git history and diff, and creates release notes, a PR description, a technical article, social copy, and machine-readable JSON. It classifies changes by Conventional Commits **or by plain-language reading** — so Chinese commit messages work as well as `feat:`-prefixed ones — and suggests a semantic version bump. No AI API key or third-party Python dependency is required.

## What it does

- **Analyze before writing:** inspect commit categories, changed-file groups, line counts, likely breaking changes, and suggested SemVer bump with the implied target version.
- **Create a release kit:** generate categorized changelog notes, engineering impact, a release checklist, PR copy, and social copy in Chinese or English.
- **Understand real commit messages:** Conventional Commits, Chinese conventional commits (`修复(core): ...`), and plain-language subjects (`Fix edge cases in floatcheck`, `修复浮体检查的罗马数字解析`) are all classified.
- **Automate downstream work:** emit `release.json` for scripts, dashboards, or CI workflows.
- **Keep it local:** works with your existing Git repository; source code and diffs are not uploaded.

## Install

Requires Python 3.9+ and Git.

```bash
pip install tech-release-studio
```

The package is published to PyPI when a GitHub Release is published. Configure PyPI Trusted Publishing for this repository with workflow `.github/workflows/publish-pypi.yml` and environment `pypi`, then publish a GitHub Release to trigger the upload.

Or install the latest checkout:

```bash
git clone https://github.com/zzzf1ame/tech-release-studio.git
cd tech-release-studio
pip install .
```

You can also run without installing:

```bash
python3 -m tech_release_studio --help
```

## Analyze a range

Inspect changes without creating files:

```bash
trs analyze --base origin/main --head HEAD
```

Example output:

```text
2983ae3..HEAD: 11 files, 6 commits, +1585/-2 lines; suggested bump: minor; target version: 0.4.0
- [ci] grant contents:read at job level so checkout can read the private repo
- [ci] publish both wheel and sdist, drop deprecated license metadata
- [feat] classify non-Conventional commits, fix 3.9 support and version drift
- [ci] prepare trusted PyPI publishing
- [feat] expand release analysis and artifacts
- [feat] add initial release kit generator
```

Get machine-readable output:

```bash
trs analyze --base v1.2.0 --head HEAD --format json
```

## Generate a release kit

```bash
trs generate \
  --base origin/main \
  --head HEAD \
  --language zh \
  --release-version v1.3.0 \
  --out dist
```

Generated files:

| File | Use |
| --- | --- |
| `article.md` | Technical release overview with file-area breakdown and impact counts |
| `CHANGELOG.md` | Categorized notes, with scopes and breaking changes highlighted |
| `pull_request.md` | Ready-to-edit PR description with verification and migration checklists |
| `social.md` | Short release announcement with feature/fix counts |
| `release.json` | Structured analysis for CI or custom integrations |

Use `--repo /path/to/checkout` to analyze a repository other than the current directory. Supported languages are `zh` and `en`.

## How commits are classified

Classification runs in three passes, stopping at the first that succeeds:

1. **Conventional Commits** — `feat(scope): ...`, `fix: ...`, `refactor!: ...`.
2. **Chinese conventional commits** — `修复(core): ...`, `新增：...`.
3. **Plain-language heuristics** — keyword matching over the subject.

For plain-language subjects, the **earliest matching keyword wins**, because the leading verb usually carries the main intent: *"Fix refcheck bugs and add a fallback"* is a fix, not a feature. When a generic verb governs a specific object, the object decides: *"增加边界情况测试"* is work on **tests**, not a new feature.

A leading `Release vX.Y.Z:` / `发布 vX.Y.Z：` marker is stripped first, so the remainder decides the category — *"Release v0.2.0: add texcheck support"* is a feature.

A commit is treated as **breaking** when it carries a `!` marker, a `BREAKING CHANGE:` footer, or natural-language wording such as `破坏性变更` / `不兼容` / `breaking change`.

### Version suggestion

The suggested bump follows SemVer precedence: breaking change → `major`, feature → `minor`, fix/performance → `patch`, otherwise → `none`. When the current version is known, the implied target version is reported as well (`0.2.0` → `0.3.0`).

The current version is auto-detected from the repository's `pyproject.toml` (static `version = "..."` or dynamic `version = {attr = "..."}`) and falls back to the closest Git tag. Override it with `--current-version`.

This is a recommendation based on commit messages, not a substitute for maintainer review.

## Chinese output

In `--language zh` mode the section headers are translated and the **leading verb** of each subject is translated as well (`Add X` → `新增 X`, `Fix X` → `修复 X`). The technical remainder is preserved verbatim so identifiers, file names and version strings stay searchable — a commit is never machine-paraphrased into something it did not say.

## Development

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT
