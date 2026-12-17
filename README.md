# Tech Release Studio

Turn Git changes into polished technical posts, release notes, and social copy.

## Why

Shipping code should not require rewriting the same story three times. Tech Release Studio reads a Git diff and generates a consistent release kit for developers and maintainers.

## Features

- Summarizes changed files and commit history
- Generates technical Markdown content in Chinese or English
- Produces a release article, release notes, and social copy
- Runs entirely locally with Python and Git
- Requires no third-party Python dependencies

## Quick start

```bash
python3 -m tech_release_studio generate \
  --base origin/main \
  --head HEAD \
  --language zh \
  --out dist
```

Install as a CLI:

```bash
pip install -e .
trs generate --base origin/main --head HEAD
```

## Generated files

- `dist/article.md`
- `dist/CHANGELOG.md`
- `dist/social.md`

## Example

```bash
python3 -m tech_release_studio generate \
  --base HEAD~1 \
  --head HEAD \
  --language en
```

## License

MIT
