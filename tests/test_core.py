import tempfile
import unittest
from pathlib import Path

from tech_release_studio.core import ChangeSet, generate_article, write_outputs


class ChangeSetTests(unittest.TestCase):
    def setUp(self):
        self.changes = ChangeSet(
            base="v1",
            head="v2",
            commits=("Add release generator", "Update documentation"),
            changed_files=("src/app.py", "tests/test_app.py", "README.md"),
            diff=" 3 files changed, 42 insertions(+)",
        )

    def test_zh_article_contains_summary_and_files(self):
        article = generate_article(self.changes, "zh")
        self.assertIn("本次发布：Add release generator", article)
        self.assertIn("`src/app.py`", article)
        self.assertIn("发布检查", article)

    def test_writes_all_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            written = write_outputs(self.changes, Path(directory), "en")
            self.assertEqual({path.name for path in written}, {
                "article.md",
                "CHANGELOG.md",
                "social.md",
            })


if __name__ == "__main__":
    unittest.main()
