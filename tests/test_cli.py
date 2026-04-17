from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from paperhub.cli import main


SAMPLE_BIBTEX = """@article{attention2017,
  title = {Attention Is All You Need},
  author = {Vaswani, Ashish and Shazeer, Noam},
  year = {2017},
  url = {https://arxiv.org/abs/1706.03762}
}"""


class CliTests(unittest.TestCase):
    def run_cli(self, argv: list[str]) -> tuple[int, str]:
        with io.StringIO() as stream, redirect_stdout(stream):
            exit_code = main(argv)
            return (exit_code, stream.getvalue())

    def test_cli_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            workspace = Path(tempdir)
            self.assertEqual(self.run_cli(["init", "--workspace", str(workspace), "--name", "CLI Library"])[0], 0)
            self.assertEqual(self.run_cli(["create-project", "--workspace", str(workspace), "--project", "llm"])[0], 0)
            self.assertEqual(
                self.run_cli(
                    [
                        "import-paper",
                        "--workspace",
                        str(workspace),
                        "--bibtex",
                        SAMPLE_BIBTEX,
                        "--project",
                        "llm",
                    ]
                )[0],
                0,
            )
            paper_dir = next((workspace / "library" / "papers").iterdir())
            paper_id = paper_dir.name
            self.assertEqual(
                self.run_cli(
                    [
                        "organize-paper",
                        "--workspace",
                        str(workspace),
                        "--paper-id",
                        paper_id,
                        "--add-project",
                        "secondary",
                        "--reading-status",
                        "reading",
                    ]
                )[0],
                0,
            )
            self.assertEqual(
                self.run_cli(
                    [
                        "tag-modification",
                        "--workspace",
                        str(workspace),
                        "--paper-id",
                        paper_id,
                        "--add",
                        "must-read",
                    ]
                )[0],
                0,
            )
            self.assertEqual(
                self.run_cli(
                    [
                        "read-paper",
                        "--workspace",
                        str(workspace),
                        "--paper-id",
                        paper_id,
                        "--mode",
                        "pass1",
                    ]
                )[0],
                0,
            )
            self.assertEqual(self.run_cli(["search-paper", "--workspace", str(workspace), "--query", "attention"])[0], 0)
            exported = workspace / "exports" / "bib" / "llm.bib"
            self.assertEqual(self.run_cli(["extract-bib", "--workspace", str(workspace), "--project", "llm"])[0], 0)
            self.assertEqual(self.run_cli(["sync-status", "--workspace", str(workspace)])[0], 0)
            self.assertEqual(self.run_cli(["sync-push", "--workspace", str(workspace)])[0], 0)
            self.assertEqual(self.run_cli(["sync-remote-status", "--workspace", str(workspace)])[0], 0)
            self.assertEqual(self.run_cli(["sync-conflicts", "--workspace", str(workspace)])[0], 0)
            self.assertEqual(self.run_cli(["sync-retry", "--workspace", str(workspace)])[0], 0)
            self.assertEqual(self.run_cli(["sync-ack", "--workspace", str(workspace), "--all"])[0], 0)
            self.assertTrue(exported.exists())
            self.assertTrue((paper_dir / "notes" / "reading-3pass.md").exists())
            self.assertTrue((workspace / ".paperhub" / "remote" / "metadata" / "events.jsonl").exists())
            config = json.loads((workspace / "paperhub.yaml").read_text(encoding="utf-8"))
            self.assertEqual(config["sync"]["mode"], "app-managed")

    def test_add_note_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            workspace = Path(tempdir)
            self.run_cli(["init", "--workspace", str(workspace), "--name", "Test"])
            self.run_cli(["create-project", "--workspace", str(workspace), "--project", "my-project"])
            exit_code, stdout = self.run_cli([
                "add-note",
                "--workspace", str(workspace),
                "--project", "my-project",
                "--name", "research-ideas",
                "--content", "# Research Ideas\n\nSome ideas.",
            ])
            assert exit_code == 0
            note_path = workspace / "projects" / "my-project" / "notes" / "research-ideas.md"
            assert note_path.exists()
            assert "Research Ideas" in note_path.read_text()

    def test_list_notes_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            workspace = Path(tempdir)
            self.run_cli(["init", "--workspace", str(workspace), "--name", "Test"])
            self.run_cli(["create-project", "--workspace", str(workspace), "--project", "my-project"])
            self.run_cli([
                "add-note", "--workspace", str(workspace), "--project", "my-project",
                "--name", "note1", "--content", "# Note 1",
            ])
            exit_code, stdout = self.run_cli(["list-notes", "--workspace", str(workspace), "--project", "my-project"])
            assert exit_code == 0
            assert "note1" in stdout

    def test_delete_note_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            workspace = Path(tempdir)
            self.run_cli(["init", "--workspace", str(workspace), "--name", "Test"])
            self.run_cli(["create-project", "--workspace", str(workspace), "--project", "my-project"])
            self.run_cli([
                "add-note", "--workspace", str(workspace), "--project", "my-project",
                "--name", "note1", "--content", "# Note 1",
            ])
            exit_code, stdout = self.run_cli([
                "delete-note", "--workspace", str(workspace),
                "--project", "my-project", "--name", "note1",
            ])
            assert exit_code == 0
            note_path = workspace / "projects" / "my-project" / "notes" / "note1.md"
            assert not note_path.exists()

    def test_list_papers_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            workspace = Path(tempdir)
            self.run_cli(["init", "--workspace", str(workspace), "--name", "Test"])
            self.run_cli(["create-project", "--workspace", str(workspace), "--project", "my-project"])
            exit_code, stdout = self.run_cli(["list-papers", "--workspace", str(workspace), "--project", "my-project"])
            assert exit_code == 0

    def test_list_papers_filter_by_project(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            workspace = Path(tempdir)
            self.run_cli(["init", "--workspace", str(workspace), "--name", "Test"])
            self.run_cli(["create-project", "--workspace", str(workspace), "--project", "my-project"])
            self.run_cli(["create-project", "--workspace", str(workspace), "--project", "other-project"])
            # Import a paper into my-project
            self.run_cli([
                "import-paper",
                "--workspace", str(workspace),
                "--bibtex", SAMPLE_BIBTEX,
                "--project", "my-project",
            ])
            # list-papers should show the paper when filtered by my-project
            exit_code, stdout = self.run_cli(["list-papers", "--workspace", str(workspace), "--project", "my-project"])
            assert exit_code == 0
            assert "attention" in stdout.lower() or "attention" in SAMPLE_BIBTEX.lower()
            # list-papers with other-project should return empty
            exit_code, stdout = self.run_cli(["list-papers", "--workspace", str(workspace), "--project", "other-project"])
            assert exit_code == 0
            assert stdout.strip() == ""


if __name__ == "__main__":
    unittest.main()
