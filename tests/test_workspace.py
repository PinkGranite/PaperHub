from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from paperhub.formats import read_data, write_data
from paperhub.runtime import load_runtime_env
from paperhub.sync_backend import SyncAdapters
from paperhub.workspace import Workspace


SAMPLE_BIBTEX = """@article{attention2017,
  title = {Attention Is All You Need},
  author = {Vaswani, Ashish and Shazeer, Noam},
  year = {2017},
  url = {https://arxiv.org/abs/1706.03762},
  abstract = {Transformers replace recurrence.}
}"""


class WorkspaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.workspace = Workspace(self.root)
        self.workspace.init("Test Library")

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_init_creates_workspace_layout(self) -> None:
        self.assertTrue((self.root / "paperhub.yaml").exists())
        self.assertTrue((self.root / "library" / "papers").exists())
        self.assertTrue((self.root / ".paperhub" / "device" / "sync" / "cursor.json").exists())
        self.assertTrue((self.root / ".paperhub" / "device" / "sync" / "queue.jsonl").exists())
        config = read_data(self.root / "paperhub.yaml")
        self.assertEqual(config["pdf_policy"]["hydration"], "on-demand")
        self.assertFalse(config["sync"]["github_transport"])
        self.assertEqual(config["sync"]["mock_metadata_backend"], "file")
        self.assertEqual(config["sync"]["mock_blob_backend"], "file")
        status = self.workspace.sync_status()
        self.assertEqual(status["pending_count"], 1)
        self.assertEqual(status["pending_operations"][0]["operation"], "workspace.initialized")

    def test_runtime_env_loads_local_env_file(self) -> None:
        env_file = self.root / ".env.paperhub.local"
        env_file.write_text("PAPERHUB_SYNC_BACKEND_MODE=real\nPAPERHUB_PG_DB=paperhub\n", encoding="utf-8")
        env = load_runtime_env(self.root)
        self.assertEqual(env["PAPERHUB_SYNC_BACKEND_MODE"], "real")
        self.assertEqual(env["PAPERHUB_PG_DB"], "paperhub")

    def test_import_dedupes_paper_id(self) -> None:
        self.workspace.create_project("llm-systems")
        first = self.workspace.import_paper(
            url=None,
            title=None,
            bibtex=SAMPLE_BIBTEX,
            project="llm-systems",
            tags=["transformer"],
            download_pdf=False,
        )
        second = self.workspace.import_paper(
            url=None,
            title=None,
            bibtex=SAMPLE_BIBTEX,
            project="llm-systems",
            tags=["foundation"],
            download_pdf=False,
        )
        self.assertEqual(first["paper_id"], second["paper_id"])
        membership = read_data(self.root / "projects" / "llm-systems" / "membership.yaml")
        self.assertEqual(len(membership["papers"]), 1)
        self.assertEqual(sorted(second["tags"]), ["foundation", "transformer"])

    def test_organize_and_tag_keep_stable_home(self) -> None:
        manifest = self.workspace.import_paper(
            url=None,
            title=None,
            bibtex=SAMPLE_BIBTEX,
            project="llm-systems",
            tags=["transformer"],
            download_pdf=False,
        )
        paper_dir = self.root / "library" / "papers" / manifest["paper_id"]
        updated = self.workspace.organize_paper(
            paper_id=manifest["paper_id"],
            add_projects=["multimodal"],
            remove_projects=[],
            reading_status="reading",
            organization_status="classified",
            paper_type="paper",
            pdf_action="none",
        )
        self.assertTrue(paper_dir.exists())
        self.assertIn("multimodal", updated["projects"])
        project_membership = read_data(self.root / "projects" / "multimodal" / "membership.yaml")
        self.assertEqual(project_membership["papers"][0]["paper_id"], manifest["paper_id"])
        global_tags = self.workspace.modify_tags(paper_id=manifest["paper_id"], add=["must-read"], remove=["transformer"], project=None)
        self.assertEqual(global_tags["tags"], ["must-read"])
        project_tags = self.workspace.modify_tags(
            paper_id=manifest["paper_id"], add=["core"], remove=[], project="multimodal"
        )
        self.assertEqual(project_tags["tags_local"], ["core"])
        updated = self.workspace.organize_paper(
            paper_id=manifest["paper_id"],
            add_projects=[],
            remove_projects=["multimodal"],
            reading_status=None,
            organization_status=None,
            paper_type=None,
            pdf_action="none",
        )
        self.assertNotIn("multimodal", updated["projects"])

    def test_create_project_preserves_existing_metadata(self) -> None:
        project_dir = self.workspace.create_project("llm-systems")
        project_manifest_path = project_dir / "project.yaml"
        project_manifest = read_data(project_manifest_path)
        project_manifest["description"] = "custom"
        project_manifest["default_tags"] = ["seed"]
        write_data(project_manifest_path, project_manifest)

        manifest = self.workspace.import_paper(
            url=None,
            title=None,
            bibtex=SAMPLE_BIBTEX,
            project="llm-systems",
            tags=[],
            download_pdf=False,
        )
        self.workspace.add_to_project(manifest["paper_id"], "llm-systems")
        preserved = read_data(project_manifest_path)
        self.assertEqual(preserved["description"], "custom")
        self.assertEqual(preserved["default_tags"], ["seed"])

    def test_read_search_and_export(self) -> None:
        manifest = self.workspace.import_paper(
            url=None,
            title=None,
            bibtex=SAMPLE_BIBTEX,
            project="llm-systems",
            tags=["transformer"],
            download_pdf=False,
        )
        note_path = self.workspace.read_paper(manifest["paper_id"], "pass1")
        self.assertTrue(note_path.exists())
        search_results = self.workspace.search_papers(query="transformers", tag=None, project=None)
        self.assertEqual(len(search_results), 1)
        self.assertEqual(search_results[0]["availability"], "remote-available")
        bib_path = self.workspace.extract_bib(project="llm-systems", paper_id=None)
        exported = bib_path.read_text(encoding="utf-8")
        self.assertIn("Attention Is All You Need", exported)

    def test_read_preserves_existing_notes_and_export_rejects_escape(self) -> None:
        manifest = self.workspace.import_paper(
            url=None,
            title=None,
            bibtex=SAMPLE_BIBTEX,
            project="llm-systems",
            tags=[],
            download_pdf=False,
        )
        note_path = self.workspace.paper_paths(manifest["paper_id"]).notes_dir / "reading-3pass.md"
        note_path.write_text("# Existing\n\nKeep me.\n", encoding="utf-8")
        self.workspace.read_paper(manifest["paper_id"], "pass2")
        content = note_path.read_text(encoding="utf-8")
        self.assertIn("Keep me.", content)
        self.assertIn("## Pass 2", content)
        with self.assertRaises(ValueError):
            self.workspace.extract_bib(project="llm-systems", paper_id=None, output_name="../../escape")

    def test_provider_backed_import_and_pdf_hydration_cycle(self) -> None:
        provider_payload = {
            "provider": "semanticscholar",
            "title": "State Space Models for Sequence Modeling",
            "authors": ["Jane Doe", "John Roe"],
            "year": 2024,
            "abstract": "A mocked provider result.",
            "url": "https://example.org/paper",
            "pdf_url": "https://example.org/paper.pdf",
            "identifiers": {
                "doi": "10.1000/mock",
                "arxiv": "",
                "semantic_scholar": "mock-paper",
                "dblp": "",
            },
            "bibtex": "",
        }

        def fake_download(url: str, destination: str) -> None:
            Path(destination).write_bytes(b"%PDF-1.4 mocked")

        with mock.patch("paperhub.workspace.resolve_source", return_value=provider_payload):
            manifest = self.workspace.import_paper(
                url=None,
                title="state space models",
                bibtex=None,
                project=None,
                tags=["ssm"],
                download_pdf=False,
            )

        self.assertEqual(manifest["provenance"]["imported_via"], "semanticscholar")
        self.assertEqual(manifest["pdf"]["availability"], "remote-available")

        with mock.patch("paperhub.workspace.download_file", side_effect=fake_download):
            hydrated = self.workspace.organize_paper(
                paper_id=manifest["paper_id"],
                add_projects=[],
                remove_projects=[],
                reading_status=None,
                organization_status=None,
                paper_type=None,
                pdf_action="hydrate",
            )

        self.assertEqual(hydrated["pdf"]["availability"], "hydrated-local")
        self.assertEqual(hydrated["pdf"]["local_presence"], "present")
        self.assertTrue(hydrated["pdf"]["remote_blob"]["key"].endswith(".pdf"))
        self.assertTrue(self.workspace.paper_paths(manifest["paper_id"]).pdf_path.exists())

        dehydrated = self.workspace.organize_paper(
            paper_id=manifest["paper_id"],
            add_projects=[],
            remove_projects=[],
            reading_status=None,
            organization_status=None,
            paper_type=None,
            pdf_action="dehydrate",
        )
        self.assertEqual(dehydrated["pdf"]["availability"], "remote-available")
        self.assertEqual(dehydrated["pdf"]["local_presence"], "absent")
        self.assertFalse(self.workspace.paper_paths(manifest["paper_id"]).pdf_path.exists())
        operations = [entry["operation"] for entry in self.workspace.sync_status()["pending_operations"]]
        self.assertIn("pdf.hydrated", operations)
        self.assertIn("pdf.dehydrated", operations)

    def test_read_full_mode_writes_three_pass_structure(self) -> None:
        manifest = self.workspace.import_paper(
            url=None,
            title=None,
            bibtex=SAMPLE_BIBTEX,
            project=None,
            tags=[],
            download_pdf=False,
        )
        note_path = self.workspace.read_paper(manifest["paper_id"], "full")
        content = note_path.read_text(encoding="utf-8")
        self.assertIn("## Pass 1", content)
        self.assertIn("## Pass 2", content)
        self.assertIn("## Pass 3", content)
        self.assertIn("Attention Is All You Need", content)

    def test_sync_status_and_ack(self) -> None:
        self.workspace.import_paper(
            url=None,
            title=None,
            bibtex=SAMPLE_BIBTEX,
            project="llm-systems",
            tags=["transformer"],
            download_pdf=False,
        )
        status = self.workspace.sync_status()
        self.assertGreaterEqual(status["pending_count"], 4)
        latest_seq = status["pending_operations"][-1]["seq"]
        acked = self.workspace.ack_sync(upto_seq=latest_seq)
        self.assertEqual(acked["pending_count"], 0)
        self.assertEqual(acked["cursor"]["acked_seq"], latest_seq)

    def test_push_sync_flushes_pending_events_to_remote_mirror(self) -> None:
        self.workspace.import_paper(
            url=None,
            title=None,
            bibtex=SAMPLE_BIBTEX,
            project="llm-systems",
            tags=["transformer"],
            download_pdf=False,
        )
        before = self.workspace.sync_status()
        self.assertGreater(before["pending_count"], 0)
        pushed = self.workspace.push_sync()
        self.assertEqual(pushed["pushed"], before["pending_count"])
        self.assertEqual(pushed["local"]["pending_count"], 0)
        self.assertGreaterEqual(pushed["remote"]["metadata"]["state"]["pushed_count"], before["pending_count"])
        self.assertTrue((self.root / ".paperhub" / "remote" / "metadata" / "events.jsonl").exists())
        self.assertTrue(pushed["remote"]["metadata"]["mirrored_artifacts"])

    def test_push_sync_mirrors_hydrated_blob(self) -> None:
        provider_payload = {
            "provider": "semanticscholar",
            "title": "Blob Mirror Test",
            "authors": ["Jane Doe"],
            "year": 2024,
            "abstract": "A mocked provider result.",
            "url": "https://example.org/paper",
            "pdf_url": "https://example.org/paper.pdf",
            "identifiers": {
                "doi": "10.1000/blob",
                "arxiv": "",
                "semantic_scholar": "blob-paper",
                "dblp": "",
            },
            "bibtex": "",
        }

        def fake_download(url: str, destination: str) -> None:
            Path(destination).write_bytes(b"%PDF-1.4 mirrored")

        with mock.patch("paperhub.workspace.resolve_source", return_value=provider_payload):
            manifest = self.workspace.import_paper(
                url=None,
                title="Blob Mirror Test",
                bibtex=None,
                project=None,
                tags=[],
                download_pdf=False,
            )
        with mock.patch("paperhub.workspace.download_file", side_effect=fake_download):
            self.workspace.organize_paper(
                paper_id=manifest["paper_id"],
                add_projects=[],
                remove_projects=[],
                reading_status=None,
                organization_status=None,
                paper_type=None,
                pdf_action="hydrate",
            )

        pushed = self.workspace.push_sync()
        self.assertTrue(pushed["remote"]["blobs"]["mirrored_blobs"])
        blob_key = read_data(self.workspace.paper_paths(manifest["paper_id"]).paper_manifest)["pdf"]["remote_blob"]["key"]
        self.assertIn(blob_key, pushed["remote"]["blobs"]["mirrored_blobs"])

    def test_push_sync_partial_metadata_success_records_retry_and_only_acks_contiguous_success(self) -> None:
        self.workspace.import_paper(
            url=None,
            title=None,
            bibtex=SAMPLE_BIBTEX,
            project="llm-systems",
            tags=["transformer"],
            download_pdf=False,
        )
        pending = self.workspace.sync_status()["pending_operations"]
        self.assertGreaterEqual(len(pending), 4)
        fail_seq = pending[1]["seq"]

        class PartialMetadataBackend:
            def push(self, entries):
                return {
                    "success_seqs": [entries[0]["seq"]],
                    "failures": [
                        {
                            "seq": fail_seq,
                            "artifact_type": entries[1]["artifact_type"],
                            "artifact_id": entries[1]["artifact_id"],
                            "error": "metadata boom",
                        }
                    ],
                    "status": {"backend": "partial-metadata"},
                }

            def status(self):
                return {"backend": "partial-metadata"}

        class NoopBlobBackend:
            def mirror_file(self, *, blob_key, source_path, metadata):
                return {"backend": "noop-blob"}

            def status(self):
                return {"backend": "noop-blob", "mirrored_blobs": []}

        with mock.patch.object(
            self.workspace,
            "_sync_adapters",
            return_value=SyncAdapters(metadata=PartialMetadataBackend(), blobs=NoopBlobBackend()),
        ):
            result = self.workspace.push_sync()

        self.assertEqual(result["pushed"], 1)
        self.assertEqual(result["failed"], 1)
        local = result["local"]
        self.assertEqual(local["cursor"]["acked_seq"], pending[0]["seq"])
        self.assertIn(str(fail_seq), local["retry_state"]["events"])
        conflict_path = self.root / ".paperhub" / "device" / "sync" / "conflicts" / f"seq-{fail_seq}.json"
        self.assertTrue(conflict_path.exists())
        conflicts = self.workspace.sync_conflicts()
        self.assertEqual(conflicts["count"], 1)
        self.assertEqual(conflicts["conflicts"][0]["seq"], fail_seq)

    def test_push_sync_blob_failure_blocks_pdf_ack_and_records_conflict(self) -> None:
        provider_payload = {
            "provider": "semanticscholar",
            "title": "Blob Failure Test",
            "authors": ["Jane Doe"],
            "year": 2024,
            "abstract": "A mocked provider result.",
            "url": "https://example.org/paper",
            "pdf_url": "https://example.org/paper.pdf",
            "identifiers": {
                "doi": "10.1000/blob-fail",
                "arxiv": "",
                "semantic_scholar": "blob-fail",
                "dblp": "",
            },
            "bibtex": "",
        }

        def fake_download(url: str, destination: str) -> None:
            Path(destination).write_bytes(b"%PDF-1.4 mirrored")

        with mock.patch("paperhub.workspace.resolve_source", return_value=provider_payload):
            manifest = self.workspace.import_paper(
                url=None,
                title="Blob Failure Test",
                bibtex=None,
                project=None,
                tags=[],
                download_pdf=False,
            )
        with mock.patch("paperhub.workspace.download_file", side_effect=fake_download):
            self.workspace.organize_paper(
                paper_id=manifest["paper_id"],
                add_projects=[],
                remove_projects=[],
                reading_status=None,
                organization_status=None,
                paper_type=None,
                pdf_action="hydrate",
            )
        pending = self.workspace.sync_status()["pending_operations"]
        pdf_seq = next(entry["seq"] for entry in pending if entry["artifact_type"] == "pdf" and entry["artifact_id"] == manifest["paper_id"])

        class SuccessMetadataBackend:
            def push(self, entries):
                return {
                    "success_seqs": [entry["seq"] for entry in entries],
                    "failures": [],
                    "status": {"backend": "success-metadata"},
                }

            def status(self):
                return {"backend": "success-metadata"}

        class FailingBlobBackend:
            def mirror_file(self, *, blob_key, source_path, metadata):
                raise RuntimeError("blob boom")

            def status(self):
                return {"backend": "failing-blob", "mirrored_blobs": []}

        with mock.patch.object(
            self.workspace,
            "_sync_adapters",
            return_value=SyncAdapters(metadata=SuccessMetadataBackend(), blobs=FailingBlobBackend()),
        ):
            result = self.workspace.push_sync()

        self.assertGreaterEqual(result["failed"], 1)
        self.assertLess(result["local"]["cursor"]["acked_seq"], pdf_seq)
        self.assertIn(str(pdf_seq), result["local"]["retry_state"]["events"])
        conflict_path = self.root / ".paperhub" / "device" / "sync" / "conflicts" / f"seq-{pdf_seq}.json"
        self.assertTrue(conflict_path.exists())

    def test_sync_retry_clears_conflict_after_successful_retry(self) -> None:
        self.workspace.import_paper(
            url=None,
            title=None,
            bibtex=SAMPLE_BIBTEX,
            project="llm-systems",
            tags=["transformer"],
            download_pdf=False,
        )
        pending = self.workspace.sync_status()["pending_operations"]
        fail_seq = pending[1]["seq"]

        class PartialMetadataBackend:
            def push(self, entries):
                return {
                    "success_seqs": [],
                    "failures": [
                        {
                            "seq": fail_seq,
                            "artifact_type": entries[0]["artifact_type"],
                            "artifact_id": entries[0]["artifact_id"],
                            "error": "metadata boom",
                        }
                    ],
                    "status": {"backend": "partial-metadata"},
                }

            def status(self):
                return {"backend": "partial-metadata"}

        class NoopBlobBackend:
            def mirror_file(self, *, blob_key, source_path, metadata):
                return {"backend": "noop-blob"}

            def status(self):
                return {"backend": "noop-blob", "mirrored_blobs": []}

        with mock.patch.object(
            self.workspace,
            "_sync_adapters",
            return_value=SyncAdapters(metadata=PartialMetadataBackend(), blobs=NoopBlobBackend()),
        ):
            self.workspace.push_sync()

        class SuccessMetadataBackend:
            def push(self, entries):
                return {
                    "success_seqs": [entry["seq"] for entry in entries],
                    "failures": [],
                    "status": {"backend": "success-metadata"},
                }

            def status(self):
                return {"backend": "success-metadata"}

        with mock.patch.object(
            self.workspace,
            "_sync_adapters",
            return_value=SyncAdapters(metadata=SuccessMetadataBackend(), blobs=NoopBlobBackend()),
        ):
            result = self.workspace.sync_retry(seq=fail_seq)

        self.assertEqual(result["failed"], 0)
        self.assertNotIn(str(fail_seq), result["local"]["retry_state"]["events"])
        conflict_path = self.root / ".paperhub" / "device" / "sync" / "conflicts" / f"seq-{fail_seq}.json"
        self.assertFalse(conflict_path.exists())

    def test_sync_repair_skip_hides_failed_seq_from_pending(self) -> None:
        self.workspace.import_paper(
            url=None,
            title=None,
            bibtex=SAMPLE_BIBTEX,
            project="llm-systems",
            tags=["transformer"],
            download_pdf=False,
        )
        pending = self.workspace.sync_status()["pending_operations"]
        fail_seq = pending[1]["seq"]

        class PartialMetadataBackend:
            def push(self, entries):
                return {
                    "success_seqs": [entries[0]["seq"]],
                    "failures": [
                        {
                            "seq": fail_seq,
                            "artifact_type": entries[1]["artifact_type"],
                            "artifact_id": entries[1]["artifact_id"],
                            "error": "metadata boom",
                        }
                    ],
                    "status": {"backend": "partial-metadata"},
                }

            def status(self):
                return {"backend": "partial-metadata"}

        class NoopBlobBackend:
            def mirror_file(self, *, blob_key, source_path, metadata):
                return {"backend": "noop-blob"}

            def status(self):
                return {"backend": "noop-blob", "mirrored_blobs": []}

        with mock.patch.object(
            self.workspace,
            "_sync_adapters",
            return_value=SyncAdapters(metadata=PartialMetadataBackend(), blobs=NoopBlobBackend()),
        ):
            self.workspace.push_sync()

        repaired = self.workspace.sync_repair(seq=fail_seq, strategy="skip")
        self.assertNotIn(str(fail_seq), repaired["local"]["retry_state"]["events"])
        remaining = [entry["seq"] for entry in repaired["local"]["pending_operations"]]
        self.assertNotIn(fail_seq, remaining)

    def test_repeat_import_preserves_hydrated_pdf_state(self) -> None:
        provider_payload = {
            "provider": "semanticscholar",
            "title": "Hydration Preservation Test",
            "authors": ["Jane Doe"],
            "year": 2024,
            "abstract": "A mocked provider result.",
            "url": "https://example.org/paper",
            "pdf_url": "https://example.org/paper.pdf",
            "identifiers": {
                "doi": "10.1000/mock",
                "arxiv": "",
                "semantic_scholar": "mock-paper",
                "dblp": "",
            },
            "bibtex": "",
        }

        def fake_download(url: str, destination: str) -> None:
            Path(destination).write_bytes(b"%PDF-1.4 mocked")

        with mock.patch("paperhub.workspace.resolve_source", return_value=provider_payload):
            manifest = self.workspace.import_paper(
                url=None,
                title="Hydration Preservation Test",
                bibtex=None,
                project=None,
                tags=[],
                download_pdf=False,
            )
        with mock.patch("paperhub.workspace.download_file", side_effect=fake_download):
            self.workspace.organize_paper(
                paper_id=manifest["paper_id"],
                add_projects=[],
                remove_projects=[],
                reading_status=None,
                organization_status=None,
                paper_type=None,
                pdf_action="hydrate",
            )

        hydrated_before = read_data(self.workspace.paper_paths(manifest["paper_id"]).paper_manifest)["pdf"]

        with mock.patch("paperhub.workspace.resolve_source", return_value=provider_payload):
            repeated = self.workspace.import_paper(
                url=None,
                title="Hydration Preservation Test",
                bibtex=None,
                project=None,
                tags=["follow-up"],
                download_pdf=False,
            )

        self.assertEqual(repeated["pdf"]["availability"], "hydrated-local")
        self.assertEqual(repeated["pdf"]["local_presence"], "present")
        self.assertEqual(repeated["pdf"]["hydration_state"], "hydrated")
        self.assertEqual(repeated["pdf"]["content_hash"], hydrated_before["content_hash"])
        self.assertTrue(self.workspace.paper_paths(manifest["paper_id"]).pdf_path.exists())

    def test_add_project_note(self) -> None:
        self.workspace.create_project("my-project")
        note_path = self.workspace.add_project_note("my-project", "research-ideas", "# Research Ideas\n\nSome ideas.")
        assert note_path.exists()
        assert "Research Ideas" in note_path.read_text()
        # Verify sync event was appended
        status = self.workspace.sync_status()
        ops = [e["operation"] for e in status["pending_operations"]]
        assert "project.note.created" in ops

    def test_list_project_notes(self) -> None:
        self.workspace.create_project("my-project")
        self.workspace.add_project_note("my-project", "note1", "# Note 1")
        self.workspace.add_project_note("my-project", "note2", "# Note 2")
        notes = self.workspace.list_project_notes("my-project")
        assert len(notes) == 2
        assert {n["name"] for n in notes} == {"note1", "note2"}
        # overview.md should be excluded
        names = [n["name"] for n in notes]
        assert "overview" not in names

    def test_delete_project_note(self) -> None:
        self.workspace.create_project("my-project")
        self.workspace.add_project_note("my-project", "note1", "# Note 1")
        self.workspace.delete_project_note("my-project", "note1")
        notes = self.workspace.list_project_notes("my-project")
        assert len(notes) == 0
        status = self.workspace.sync_status()
        ops = [e["operation"] for e in status["pending_operations"]]
        assert "project.note.deleted" in ops

    def test_add_project_note_slugifies_name(self) -> None:
        self.workspace.create_project("my-project")
        note_path = self.workspace.add_project_note("my-project", "My Research Notes", "# Title")
        assert note_path.name == "my-research-notes.md"

    def test_add_project_note_overwrites_on_duplicate(self) -> None:
        self.workspace.create_project("my-project")
        self.workspace.add_project_note("my-project", "note1", "# V1")
        self.workspace.add_project_note("my-project", "note1", "# V2")
        notes = self.workspace.list_project_notes("my-project")
        assert len(notes) == 1


if __name__ == "__main__":
    unittest.main()
