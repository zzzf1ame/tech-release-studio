# Tech Release Studio

Turn a Git range into a useful, structured release kit — not just a list of commit messages.

Tech Release Studio runs locally, reads your Git history and diff, and creates release notes, a PR description, a technical article, social copy, and machine-readable JSON. It uses Conventional Commits to group changes and suggest a semantic version bump. No AI API key or third-party Python dependency is required.

## What it does

- **Analyze before writing:** inspect commit categories, changed-file groups, line counts, likely breaking changes, and suggested SemVer bump.
- **Create a release kit:** generate categorized changelog notes, engineering impact, a release checklist, PR copy, and social copy in Chinese or English.
- **Automate downstream work:** emit `release.json` for scripts, dashboards, or CI workflows.
- **Keep it local:** works with your existing Git repository; source code and diffs are not uploaded.

## Install

Requires Python 3.9+ and Git.

```bash
pip install tech-release-studio
```

The package is published to PyPI when a GitHub Release is published. For the first release, configure PyPI Trusted Publishing for this repository with workflow `.github/workflows/publish-pypi.yml` and environment `pypi`, then publish GitHub Release `v0.2.0`.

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
  --version v1.3.0 \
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

## Commit conventions

Conventional Commit prefixes are grouped into Features (`feat`), Fixes (`fix`), Performance (`perf`), Documentation (`docs`), and Maintenance. A `!` suffix or `BREAKING CHANGE:` footer marks a breaking change.

The suggested version bump follows SemVer precedence: breaking change → `major`, feature → `minor`, fix/performance → `patch`, otherwise → `none`. This is a recommendation based on commit messages, not a substitute for maintainer review.

## Development

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT
