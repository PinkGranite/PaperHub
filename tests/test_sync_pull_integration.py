"""Integration tests for sync-pull functionality using file-based backends."""
from __future__ import annotations
import tempfile, unittest
from pathlib import Path
from unittest import mock
from paperhub.workspace import Workspace
from paperhub.sync_backend import FileMetadataBackend, FileBlobBackend, SyncAdapters
from paperhub.formats import read_data, write_data


class PullSyncIntegrationTests(unittest.TestCase):
    """Test full pull from file-based backends."""

    def test_pull_empty_remote_is_noop(self):
        """Pull with no remote artifacts returns zeros."""
        root = Path(tempfile.mkdtemp())
        ws = Workspace(root)
        ws.init("test-workspace")

        remote_root = root / "remote"
        adapters = SyncAdapters(
            metadata=FileMetadataBackend(remote_root / "metadata"),
            blobs=FileBlobBackend(remote_root / "blobs"),
        )
        with mock.patch.object(ws, "_sync_adapters", return_value=adapters):
            result = ws.pull_sync()

        self.assertEqual(result["pulled"]["workspace"], 0)
        self.assertEqual(result["pulled"]["project"], 0)
        self.assertEqual(result["pulled"]["paper"], 0)
        self.assertEqual(result["pulled"]["membership"], 0)
        self.assertEqual(result["errors"], [])

    def test_pull_project_creates_local_file(self):
        """Pulling a project artifact creates project.yaml."""
        root = Path(tempfile.mkdtemp())
        ws = Workspace(root)
        ws.init("test-workspace")

        remote_root = root / "remote"
        metadata = FileMetadataBackend(remote_root / "metadata")
        adapters = SyncAdapters(metadata=metadata, blobs=FileBlobBackend(remote_root / "blobs"))

        metadata.push([{
            "seq": 1,
            "recorded_at": "2026-04-16T00:00:00Z",
            "operation": "project.created",
            "artifact_type": "project",
            "artifact_id": "my-project",
            "payload": {"description": "Test project", "created_at": "2026-04-16T00:00:00Z"},
        }])

        with mock.patch.object(ws, "_sync_adapters", return_value=adapters):
            result = ws.pull_sync()

        self.assertEqual(result["pulled"]["project"], 1)
        project_file = ws.projects_dir / "my-project" / "project.yaml"
        self.assertTrue(project_file.exists())
        data = read_data(project_file)
        self.assertEqual(data.get("project"), "my-project")

    def test_pull_respects_seq_comparison_local_newer(self):
        """Local newer than remote → skip."""
        root = Path(tempfile.mkdtemp())
        ws = Workspace(root)
        ws.init("test-workspace")

        remote_root = root / "remote"
        metadata = FileMetadataBackend(remote_root / "metadata")
        adapters = SyncAdapters(metadata=metadata, blobs=FileBlobBackend(remote_root / "blobs"))

        paper_dir = ws.library_dir / "testpaper"
        paper_dir.mkdir(parents=True)
        write_data(paper_dir / "paper.yaml", {
            "schema_version": 1, "paper_id": "testpaper",
            "sync": {"revision": 5},
        })

        # Remote has seq=3, local has revision=5 → skip
        metadata.push([{
            "seq": 3,
            "recorded_at": "2026-04-16T00:00:00Z",
            "operation": "paper.upserted",
            "artifact_type": "paper",
            "artifact_id": "testpaper",
            "payload": {"title": "Test"},
        }])

        with mock.patch.object(ws, "_sync_adapters", return_value=adapters):
            result = ws.pull_sync()

        self.assertEqual(result["pulled"]["paper"], 0)

    def test_pull_respects_seq_comparison_remote_newer(self):
        """Remote newer than local → pull."""
        root = Path(tempfile.mkdtemp())
        ws = Workspace(root)
        ws.init("test-workspace")

        remote_root = root / "remote"
        metadata = FileMetadataBackend(remote_root / "metadata")
        adapters = SyncAdapters(metadata=metadata, blobs=FileBlobBackend(remote_root / "blobs"))

        paper_dir = ws.library_dir / "testpaper"
        paper_dir.mkdir(parents=True)
        write_data(paper_dir / "paper.yaml", {
            "schema_version": 1, "paper_id": "testpaper",
            "sync": {"revision": 3},
        })

        # Remote has seq=5, local has revision=3 → pull
        metadata.push([{
            "seq": 5,
            "recorded_at": "2026-04-16T00:00:00Z",
            "operation": "paper.upserted",
            "artifact_type": "paper",
            "artifact_id": "testpaper",
            "payload": {"title": "Updated Title", "authors": [], "year": "2024", "workspace_name": "test-workspace"},
        }])

        with mock.patch.object(ws, "_sync_adapters", return_value=adapters):
            result = ws.pull_sync()

        self.assertEqual(result["pulled"]["paper"], 1)
        data = read_data(paper_dir / "paper.yaml")
        self.assertEqual(data.get("title"), "Updated Title")

    def test_pull_orders_by_dependency(self):
        """Artifacts pulled in order: workspace → project → paper → membership."""
        root = Path(tempfile.mkdtemp())
        ws = Workspace(root)
        ws.init("test-workspace")

        remote_root = root / "remote"
        metadata = FileMetadataBackend(remote_root / "metadata")
        adapters = SyncAdapters(metadata=metadata, blobs=FileBlobBackend(remote_root / "blobs"))

        # Push out of order
        metadata.push([{
            "seq": 4,
            "recorded_at": "2026-04-16T00:00:00Z",
            "operation": "project.membership.updated",
            "artifact_type": "membership",
            "artifact_id": "proj:p1",
            "payload": {"project": "proj", "paper_id": "p1", "papers": []},
        }])
        metadata.push([{
            "seq": 3,
            "recorded_at": "2026-04-16T00:00:00Z",
            "operation": "paper.upserted",
            "artifact_type": "paper",
            "artifact_id": "p1",
            "payload": {"title": "Paper 1", "authors": [], "year": "2024", "workspace_name": "test-workspace"},
        }])
        metadata.push([{
            "seq": 2,
            "recorded_at": "2026-04-16T00:00:00Z",
            "operation": "project.created",
            "artifact_type": "project",
            "artifact_id": "proj",
            "payload": {"description": ""},
        }])
        metadata.push([{
            "seq": 1,
            "recorded_at": "2026-04-16T00:00:00Z",
            "operation": "workspace.initialized",
            "artifact_type": "workspace",
            "artifact_id": "test-workspace",
            "payload": {},
        }])

        pulled_types = []

        orig_ws = ws._pull_workspace_artifact
        orig_proj = ws._pull_project_artifact
        orig_paper = ws._pull_paper_artifact
        orig_mem = ws._pull_membership_artifact

        def make_tracker(name, orig):
            def wrapper(self, *args, **kwargs):
                pulled_types.append(name)
                return orig(self, *args, **kwargs)
            return wrapper

        ws._pull_workspace_artifact = make_tracker("workspace", orig_ws)
        ws._pull_project_artifact = make_tracker("project", orig_proj)
        ws._pull_paper_artifact = make_tracker("paper", orig_paper)
        ws._pull_membership_artifact = make_tracker("membership", orig_mem)

        with mock.patch.object(ws, "_sync_adapters", return_value=adapters):
            ws.pull_sync()

        self.assertEqual(pulled_types, ["workspace", "project", "paper", "membership"])

    def test_pull_with_artifact_type_filter(self):
        """--artifact-type filters to only that type."""
        root = Path(tempfile.mkdtemp())
        ws = Workspace(root)
        ws.init("test-workspace")

        remote_root = root / "remote"
        metadata = FileMetadataBackend(remote_root / "metadata")
        adapters = SyncAdapters(metadata=metadata, blobs=FileBlobBackend(remote_root / "blobs"))

        metadata.push([{
            "seq": 1, "recorded_at": "2026-04-16T00:00:00Z",
            "operation": "paper.upserted", "artifact_type": "paper",
            "artifact_id": "p1", "payload": {"title": "Paper 1", "authors": [], "year": "2024", "workspace_name": "test-workspace"},
        }])
        metadata.push([{
            "seq": 2, "recorded_at": "2026-04-16T00:00:00Z",
            "operation": "project.created", "artifact_type": "project",
            "artifact_id": "proj1", "payload": {},
        }])

        with mock.patch.object(ws, "_sync_adapters", return_value=adapters):
            result = ws.pull_sync(artifact_type="paper")

        self.assertEqual(result["pulled"]["paper"], 1)
        self.assertEqual(result["pulled"]["project"], 0)


if __name__ == "__main__":
    unittest.main()
