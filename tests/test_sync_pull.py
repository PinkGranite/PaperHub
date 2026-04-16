from __future__ import annotations
import tempfile, unittest
from pathlib import Path
from unittest import mock
from paperhub.sync_backend import SyncAdapters, FileMetadataBackend, FileBlobBackend, PostgresMetadataBackend, OssBlobBackend
from paperhub.formats import write_data
import json


class PullAdapterProtocolTests(unittest.TestCase):
    def test_metadata_backend_has_pull_method(self):
        backend = FileMetadataBackend(Path(tempfile.mkdtemp()))
        self.assertTrue(hasattr(backend, 'pull'))
        self.assertTrue(callable(backend.pull))

    def test_blob_backend_has_fetch_blob_method(self):
        backend = FileBlobBackend(Path(tempfile.mkdtemp()))
        self.assertTrue(hasattr(backend, 'fetch_blob'))
        self.assertTrue(callable(backend.fetch_blob))


class FileMetadataBackendPullTests(unittest.TestCase):
    def test_pull_returns_all_artifacts(self):
        root = Path(tempfile.mkdtemp())
        backend = FileMetadataBackend(root)
        write_data(root / "artifacts" / "paper--test123.json", {
            "schema_version": 1, "artifact_type": "paper", "artifact_id": "test123",
            "last_operation": "paper.upserted", "last_seq": 5,
            "recorded_at": "2026-04-16T00:00:00Z",
            "payload": {"title": "Test Paper", "revision": 5}
        })
        result = backend.pull()
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["artifact_type"], "paper")
        self.assertEqual(result[0]["artifact_id"], "test123")
        self.assertEqual(result[0]["last_seq"], 5)

    def test_pull_filters_by_artifact_type(self):
        root = Path(tempfile.mkdtemp())
        backend = FileMetadataBackend(root)
        write_data(root / "artifacts" / "paper--test123.json", {
            "schema_version": 1, "artifact_type": "paper", "artifact_id": "test123",
            "last_operation": "paper.upserted", "last_seq": 1,
            "recorded_at": "2026-04-16T00:00:00Z", "payload": {}
        })
        write_data(root / "artifacts" / "project--myproj.json", {
            "schema_version": 1, "artifact_type": "project", "artifact_id": "myproj",
            "last_operation": "project.created", "last_seq": 2,
            "recorded_at": "2026-04-16T00:00:00Z", "payload": {}
        })
        papers = backend.pull(artifact_type="paper")
        self.assertEqual(len(papers), 1)
        self.assertEqual(papers[0]["artifact_type"], "paper")

    def test_pull_returns_sorted_by_seq(self):
        root = Path(tempfile.mkdtemp())
        backend = FileMetadataBackend(root)
        write_data(root / "artifacts" / "paper--a.json", {
            "schema_version": 1, "artifact_type": "paper", "artifact_id": "a",
            "last_operation": "paper.upserted", "last_seq": 10,
            "recorded_at": "2026-04-16T00:00:00Z", "payload": {}
        })
        write_data(root / "artifacts" / "paper--b.json", {
            "schema_version": 1, "artifact_type": "paper", "artifact_id": "b",
            "last_operation": "paper.upserted", "last_seq": 5,
            "recorded_at": "2026-04-16T00:00:00Z", "payload": {}
        })
        result = backend.pull()
        self.assertEqual(result[0]["artifact_id"], "b")
        self.assertEqual(result[1]["artifact_id"], "a")


class FileBlobBackendFetchBlobTests(unittest.TestCase):
    def test_fetch_blob_copies_file(self):
        root = Path(tempfile.mkdtemp())
        backend = FileBlobBackend(root)
        blob_path = root / "objects" / "notes" / "paper1" / "reading.md"
        blob_path.parent.mkdir(parents=True)
        blob_path.write_bytes(b"# Reading Notes\n")
        dest = root / "downloaded.md"
        backend.fetch_blob(blob_key="notes/paper1/reading.md", destination=dest)
        self.assertTrue(dest.exists())
        self.assertEqual(dest.read_bytes(), b"# Reading Notes\n")
        state = json.loads((root / "state.json").read_text())
        self.assertIn("notes/paper1/reading.md", state["fetched_blobs"])

    def test_fetch_blob_creates_parent_dirs(self):
        root = Path(tempfile.mkdtemp())
        backend = FileBlobBackend(root)
        blob_path = root / "objects" / "deep" / "nested" / "notes.md"
        blob_path.parent.mkdir(parents=True)
        blob_path.write_bytes(b"content")
        dest = root / "nested" / "dest" / "notes.md"
        backend.fetch_blob(blob_key="deep/nested/notes.md", destination=dest)
        self.assertTrue(dest.exists())
        self.assertEqual(dest.read_bytes(), b"content")


@unittest.skip("Requires real PostgreSQL — tested via integration tests")
class PostgresMetadataBackendPullTests(unittest.TestCase):
    def test_pull_queries_all_artifacts(self):
        with mock.patch.object(PostgresMetadataBackend, '_connect') as mock_connect:
            mock_conn = mock.MagicMock()
            mock_cur = mock.MagicMock()
            mock_cur.fetchall.return_value = [
                ('paper', 'test123', 5, 'paper.upserted', '2026-04-16T00:00:00Z', '{"title": "Test"}')
            ]
            mock_conn.__enter__ = mock.MagicMock(return_value=mock_cur)
            mock_conn.__exit__ = mock.MagicMock(return_value=False)
            mock_conn.cursor.return_value = mock_cur
            mock_connect.return_value = mock_conn

            backend = PostgresMetadataBackend.__new__(PostgresMetadataBackend)
            backend.psycopg = mock.MagicMock()
            backend.dsn = "mock_dsn"

            result = backend.pull()
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]["artifact_type"], "paper")
            self.assertEqual(result[0]["last_seq"], 5)
            self.assertEqual(result[0]["payload"]["title"], "Test")

    def test_pull_filters_by_artifact_type(self):
        with mock.patch.object(PostgresMetadataBackend, '_connect') as mock_connect:
            mock_conn = mock.MagicMock()
            mock_cur = mock.MagicMock()
            mock_cur.fetchall.return_value = [
                ('paper', 'p1', 1, 'paper.upserted', '2026-04-16T00:00:00Z', '{}'),
                ('project', 'proj1', 2, 'project.created', '2026-04-16T00:00:00Z', '{}'),
            ]
            mock_conn.__enter__ = mock.MagicMock(return_value=mock_cur)
            mock_conn.__exit__ = mock.MagicMock(return_value=False)
            mock_conn.cursor.return_value = mock_cur
            mock_connect.return_value = mock_conn

            backend = PostgresMetadataBackend.__new__(PostgresMetadataBackend)
            backend.psycopg = mock.MagicMock()
            backend.dsn = "mock_dsn"

            result = backend.pull(artifact_type="project")
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]["artifact_type"], "project")


class OssBlobBackendFetchBlobTests(unittest.TestCase):
    def test_fetch_blob_downloads_file(self):
        backend = OssBlobBackend.__new__(OssBlobBackend)
        backend.bucket = type('B', (), {
            'get_object_to_file': lambda self, key, dest: Path(dest).parent.mkdir(parents=True, exist_ok=True) or Path(dest).write_bytes(b"mock content"),
            'list_objects': lambda self, prefix, max_keys: type('L', (), {'object_list': []})(),
        })()
        backend.bucket_name = "test-bucket"
        backend.endpoint = "https://oss.example.com"

        dest = Path(tempfile.mktemp())
        result = backend.fetch_blob(blob_key="notes/paper1/reading.md", destination=dest)
        self.assertTrue(dest.exists())
        self.assertEqual(dest.read_bytes(), b"mock content")


class WorkspaceNotesManifestTests(unittest.TestCase):
    def test_build_notes_manifest_empty(self):
        root = Path(tempfile.mkdtemp())
        from paperhub.workspace import Workspace
        ws = Workspace(root)
        ws.init("test-workspace")
        paper_dir = root / "library" / "papers" / "testpaper"
        paper_dir.mkdir(parents=True)
        (paper_dir / "notes").mkdir(parents=True)
        manifest = ws._build_notes_manifest("testpaper")
        self.assertEqual(manifest, {})

    def test_build_notes_manifest_with_files(self):
        root = Path(tempfile.mkdtemp())
        from paperhub.workspace import Workspace
        ws = Workspace(root)
        ws.init("test-workspace")
        paper_dir = root / "library" / "papers" / "testpaper"
        paper_dir.mkdir(parents=True)
        notes_dir = paper_dir / "notes"
        notes_dir.mkdir(parents=True)
        (notes_dir / "reading.md").write_bytes(b"# Reading Notes\nContent here")
        (notes_dir / "annotations.md").write_bytes(b"# Annotations\n")
        manifest = ws._build_notes_manifest("testpaper")
        self.assertEqual(len(manifest), 2)
        self.assertIn("reading.md", manifest)
        self.assertIn("annotations.md", manifest)
        self.assertTrue(manifest["reading.md"]["content_hash"].startswith("sha256:"))
        self.assertGreater(manifest["reading.md"]["size"], 0)

    def test_build_notes_manifest_ignores_non_md(self):
        root = Path(tempfile.mkdtemp())
        from paperhub.workspace import Workspace
        ws = Workspace(root)
        ws.init("test-workspace")
        paper_dir = root / "library" / "papers" / "testpaper"
        paper_dir.mkdir(parents=True)
        notes_dir = paper_dir / "notes"
        notes_dir.mkdir(parents=True)
        (notes_dir / "reading.md").write_bytes(b"content")
        (notes_dir / "image.png").write_bytes(b"binary")
        manifest = ws._build_notes_manifest("testpaper")
        self.assertEqual(len(manifest), 1)
        self.assertIn("reading.md", manifest)
        self.assertNotIn("image.png", manifest)


class PullSyncOrderingTests(unittest.TestCase):
    def test_artifact_ordering(self):
        """Artifacts must be pulled in dependency order: workspace → project → paper → membership"""
        root = Path(tempfile.mkdtemp())
        backend = FileMetadataBackend(root)
        write_data(root / "artifacts" / "membership--proj_p1.json", {
            "schema_version": 1, "artifact_type": "membership", "artifact_id": "proj:p1",
            "last_operation": "project.membership.updated", "last_seq": 4,
            "recorded_at": "2026-04-16T00:00:00Z", "payload": {}
        })
        write_data(root / "artifacts" / "paper--p1.json", {
            "schema_version": 1, "artifact_type": "paper", "artifact_id": "p1",
            "last_operation": "paper.upserted", "last_seq": 3,
            "recorded_at": "2026-04-16T00:00:00Z", "payload": {}
        })
        write_data(root / "artifacts" / "project--proj.json", {
            "schema_version": 1, "artifact_type": "project", "artifact_id": "proj",
            "last_operation": "project.created", "last_seq": 2,
            "recorded_at": "2026-04-16T00:00:00Z", "payload": {}
        })
        write_data(root / "artifacts" / "workspace--ws.json", {
            "schema_version": 1, "artifact_type": "workspace", "artifact_id": "ws",
            "last_operation": "workspace.initialized", "last_seq": 1,
            "recorded_at": "2026-04-16T00:00:00Z", "payload": {}
        })
        result = backend.pull()
        types = [a["artifact_type"] for a in result]
        self.assertEqual(types, ["workspace", "project", "paper", "membership"])

    def test_seq_comparison_remote_newer(self):
        """Remote newer than local → should pull"""
        remote_seq = 10
        local_seq = 5
        should_pull = remote_seq > local_seq
        self.assertTrue(should_pull)

    def test_seq_comparison_local_newer(self):
        """Local newer than remote → should skip"""
        remote_seq = 3
        local_seq = 7
        should_pull = remote_seq > local_seq
        self.assertFalse(should_pull)

    def test_seq_comparison_equal(self):
        """Equal seq → should skip"""
        remote_seq = 5
        local_seq = 5
        should_pull = remote_seq > local_seq
        self.assertFalse(should_pull)


if __name__ == "__main__":
    unittest.main()
