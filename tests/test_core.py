import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tech_release_studio.core import (
    ChangeSet,
    changes_to_dict,
    generate_article,
    generate_pull_request,
    generate_release_notes,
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


if __name__ == "__main__":
    unittest.main()
