import json
import re
import unittest

from ctt.config import REPO_ROOT

LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
PAGES = [REPO_ROOT / "README.md", REPO_ROOT / "CHANGELOG.md", *sorted((REPO_ROOT / "docs").glob("*.md")),
         *sorted((REPO_ROOT / "docs" / "adr").glob("*.md"))]


class DocsTest(unittest.TestCase):
    def test_the_readme_stays_an_overview(self):
        # 0.36: the README is the way in (what it is, install, one line per command); the rest lives under docs/
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(readme.splitlines()), 80, "README dài quá 80 dòng — chuyển phần chi tiết sang docs/")
        for path in (REPO_ROOT / "commands").glob("*.md"):
            self.assertIn(f"`/token-tools:{path.stem}`", readme, f"README thiếu lệnh {path.stem}")
            self.assertIn(f"/token-tools:{path.stem}", (REPO_ROOT / "docs" / "lenh.md").read_text(encoding="utf-8"),
                          f"docs/lenh.md thiếu lệnh {path.stem}")

    def test_every_link_between_the_pages_leads_to_a_file(self):
        for page in PAGES:
            for target in LINK.findall(page.read_text(encoding="utf-8")):
                if re.match(r"[a-z]+:", target):
                    continue
                self.assertTrue((page.parent / target).exists(), f"{page.relative_to(REPO_ROOT)}: liên kết {target} không có")

    def test_the_changelog_starts_with_the_version_being_shipped(self):
        version = json.loads((REPO_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
        headings = re.findall(r"^## (\S+)", (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
        self.assertEqual(headings[0], version, "CHANGELOG.md chưa có mục cho version trong plugin.json")
        from ctt import __version__
        self.assertEqual(__version__, version, "ctt/__init__.py khác version trong plugin.json")

    def test_every_decision_record_is_in_the_index(self):
        index = (REPO_ROOT / "docs" / "adr" / "README.md").read_text(encoding="utf-8")
        for path in (REPO_ROOT / "docs" / "adr").glob("0*.md"):
            self.assertIn(f"({path.name})", index, path.name)
            text = path.read_text(encoding="utf-8")
            for part in ("## Bối cảnh", "## Quyết định", "## Hệ quả"):
                self.assertIn(part, text, f"{path.name} thiếu mục {part}")


if __name__ == "__main__":
    unittest.main()
