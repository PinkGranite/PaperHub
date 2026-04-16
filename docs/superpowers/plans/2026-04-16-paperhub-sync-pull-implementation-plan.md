# PaperHub Sync-Pull Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement `paperhub sync-pull` command that bootstraps a workspace from existing remote backends (PostgreSQL + OSS), making sync a true bidirectional operation.

**Architecture:** Extend the existing adapter protocol with `pull()` (metadata) and `fetch_blob()` (blobs). Workspace orchestrates pull by comparing remote `last_seq` vs local `sync.revision`, writing local files from remote artifacts, and downloading note blobs from OSS. Notes are pushed to/pulled from OSS as separate blobs keyed by `notes/{paper_id}/{filename}`.

**Tech Stack:** Python, psycopg (PostgreSQL), oss2 (Alibaba Cloud OSS)

---

## File Map

- `paperhub/sync_backend.py` — Protocol changes + implementation in all 4 backends
- `paperhub/workspace.py` — `pull_sync()` method + notes push on sync + cursor `last_pulled_at`
- `paperhub/cli.py` — `sync-pull` subcommand
- `tests/test_sync_pull.py` — Unit tests for pull logic with mock adapters
- `tests/test_sync_pull_integration.py` — Integration tests with real PostgreSQL (or testcontainer)
- `skills/paperhub-sync/SKILL.md` — Update to document pull command

---

## Task 1: Add `pull()` to MetadataBackend and `fetch_blob()` to BlobBackend protocols

**Files:**
- Modify: `paperhub/sync_backend.py:12-25` (protocol definitions)

- [ ] **Step 1: Write the failing test**

In `tests/test_sync_pull.py` (new file):

```python
from __future__ import annotations
import tempfile, unittest
from pathlib import Path
from unittest import mock
from paperhub.sync_backend import SyncAdapters, FileMetadataBackend, FileBlobBackend

class PullAdapterProtocolTests(unittest.TestCase):
    def test_metadata_backend_has_pull_method(self):
        backend = FileMetadataBackend(Path(tempfile.mkdtemp()))
        self.assertTrue(hasattr(backend, 'pull'))
        self.assertTrue(callable(backend.pull))

    def test_blob_backend_has_fetch_blob_method(self):
        backend = FileBlobBackend(Path(tempfile.mkdtemp()))
        self.assertTrue(hasattr(backend, 'fetch_blob'))
        self.assertTrue(callable(backend.fetch_blob))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_sync_pull.py::PullAdapterProtocolTests::test_metadata_backend_has_pull_method -v`
Expected: FAIL — AttributeError: 'FileMetadataBackend' object has no attribute 'pull'

- [ ] **Step 3: Write minimal implementation**

In `paperhub/sync_backend.py`, update the protocol definitions:

```python
class MetadataBackend(Protocol):
    def push(self, entries: list[dict[str, Any]]) -> dict[str, Any]:
        ...

    def pull(self, artifact_type: str | None = None) -> list[dict[str, Any]]:
        ...

    def status(self) -> dict[str, Any]:
        ...


class BlobBackend(Protocol):
    def mirror_file(self, *, blob_key: str, source_path: Path, metadata: dict[str, Any]) -> dict[str, Any]:
        ...

    def fetch_blob(self, *, blob_key: str, destination: Path) -> dict[str, Any]:
        ...

    def status(self) -> dict[str, Any]:
        ...
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_sync_pull.py::PullAdapterProtocolTests -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add paperhub/sync_backend.py tests/test_sync_pull.py
git commit -m "feat: add pull/fetch_blob to sync adapter protocols"
```

---

## Task 2: Implement `pull()` in FileMetadataBackend

**Files:**
- Modify: `paperhub/sync_backend.py:34-98` (FileMetadataBackend class)

- [ ] **Step 1: Write the failing test**

In `tests/test_sync_pull.py`:

```python
def test_file_metadata_backend_pull_returns_all_artifacts(self):
    root = Path(tempfile.mkdtemp())
    backend = FileMetadataBackend(root)
    # Write a couple of artifact files
    from paperhub.formats import write_data
    write_data(root / "artifacts" / "paper--test123.json", {
        "schema_version": 1, "artifact_type": "paper", "artifact_id": "test123",
        "last_operation": "paper.upserted", "last_seq": 5,
        "recorded_at": "2026-04-16T00:00:00Z",
        "payload": {"title": "Test Paper", "revision": 5}
    })
    result = backend.pull()
    assert len(result) == 1
    assert result[0]["artifact_type"] == "paper"
    assert result[0]["artifact_id"] == "test123"
    assert result[0]["last_seq"] == 5

def test_file_metadata_backend_pull_filters_by_artifact_type(self):
    root = Path(tempfile.mkdtemp())
    backend = FileMetadataBackend(root)
    from paperhub.formats import write_data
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
    assert len(papers) == 1
    assert papers[0]["artifact_type"] == "paper"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_sync_pull.py::FileMetadataBackendPullTests -v`
Expected: FAIL — FileMetadataBackend has no pull method (from Task 1)

- [ ] **Step 3: Write minimal implementation**

Add to `FileMetadataBackend` class:

```python
def pull(self, artifact_type: str | None = None) -> list[dict[str, Any]]:
    artifacts = []
    for path in self.artifacts_dir.glob("*.json"):
        data = read_data(path)
        if artifact_type is None or data.get("artifact_type") == artifact_type:
            artifacts.append({
                "artifact_type": data["artifact_type"],
                "artifact_id": data["artifact_id"],
                "last_seq": data["last_seq"],
                "last_operation": data["last_operation"],
                "recorded_at": data["recorded_at"],
                "payload": data["payload"],
            })
    return sorted(artifacts, key=lambda a: a["last_seq"])
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_sync_pull.py::FileMetadataBackendPullTests -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add paperhub/sync_backend.py tests/test_sync_pull.py
git commit -m "feat: implement pull() in FileMetadataBackend"
```

---

## Task 3: Implement `fetch_blob()` in FileBlobBackend

**Files:**
- Modify: `paperhub/sync_backend.py:101-153` (FileBlobBackend class)

- [ ] **Step 1: Write the failing test**

In `tests/test_sync_pull.py`:

```python
def test_file_blob_backend_fetch_blob_copies_file(self):
    root = Path(tempfile.mkdtemp())
    backend = FileBlobBackend(root)
    # Write a blob file directly
    blob_path = root / "objects" / "notes" / "paper1" / "reading.md"
    blob_path.parent.mkdir(parents=True)
    blob_path.write_bytes(b"# Reading Notes\n")
    dest = root / "downloaded.md"
    result = backend.fetch_blob(blob_key="notes/paper1/reading.md", destination=dest)
    assert dest.exists()
    assert dest.read_bytes() == b"# Reading Notes\n"
    assert "notes/paper1/reading.md" in result["fetched_blobs"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_sync_pull.py::FileBlobBackendFetchBlobTests -v`
Expected: FAIL — AttributeError

- [ ] **Step 3: Write minimal implementation**

Add to `FileBlobBackend` class:

```python
def fetch_blob(self, *, blob_key: str, destination: Path) -> dict[str, Any]:
    source = self.blobs_dir / blob_key
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    state = read_data(self.state_path)
    fetched = state.get("fetched_blobs", [])
    if blob_key not in fetched:
        fetched.append(blob_key)
    state["fetched_blobs"] = fetched
    state["fetched_count"] = len(fetched)
    write_data(self.state_path, state)
    return self.status()
```

Also update `state.json` schema to include `fetched_blobs: list[str]` and `fetched_count: int`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_sync_pull.py::FileBlobBackendFetchBlobTests -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add paperhub/sync_backend.py tests/test_sync_pull.py
git commit -m "feat: implement fetch_blob() in FileBlobBackend"
```

---

## Task 4: Implement `pull()` in PostgresMetadataBackend

**Files:**
- Modify: `paperhub/sync_backend.py:156-277` (PostgresMetadataBackend class)

- [ ] **Step 1: Write the failing test**

In `tests/test_sync_pull.py`:

```python
def test_postgres_metadata_backend_pull_queries_all_artifacts(self):
    from paperhub.sync_backend import PostgresMetadataBackend

    class MockCursor:
        def __init__(self, rows):
            self._rows = rows
            self._index = 0
        def execute(self, query, params=None):
            pass
        def fetchall(self):
            return self._rows
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    class MockConn:
        def __init__(self, rows):
            self._rows = rows
        def cursor(self):
            return MockCursor(self._rows)
        def commit(self):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    backend = PostgresMetadataBackend.__new__(PostgresMetadataBackend)
    backend.psycopg = type('M', (), {'connect': lambda dsn: MockConn([
        ('paper', 'test123', 5, 'paper.upserted', '2026-04-16T00:00:00Z', '{"title": "Test"}')
    ])})
    backend.dsn = "mock_dsn"

    result = backend.pull()
    assert len(result) == 1
    assert result[0]["artifact_type"] == "paper"
    assert result[0]["last_seq"] == 5
    assert result[0]["payload"]["title"] == "Test"

def test_postgres_metadata_backend_pull_filters_by_artifact_type(self):
    backend = PostgresMetadataBackend.__new__(PostgresMetadataBackend)
    backend.psycopg = type('M', (), {'connect': lambda dsn: MockConn([
        ('paper', 'p1', 1, 'paper.upserted', '2026-04-16T00:00:00Z', '{}'),
        ('project', 'proj1', 2, 'project.created', '2026-04-16T00:00:00Z', '{}'),
    ])})
    backend.dsn = "mock_dsn"

    result = backend.pull(artifact_type="project")
    assert len(result) == 1
    assert result[0]["artifact_type"] == "project"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_sync_pull.py::PostgresMetadataBackendPullTests -v`
Expected: FAIL — AttributeError

- [ ] **Step 3: Write minimal implementation**

Add to `PostgresMetadataBackend` class:

```python
def pull(self, artifact_type: str | None = None) -> list[dict[str, Any]]:
    if artifact_type:
        query = "SELECT artifact_type, artifact_id, last_seq, last_operation, recorded_at, payload FROM paperhub_sync_artifacts WHERE artifact_type = %s ORDER BY last_seq"
        params = (artifact_type,)
    else:
        query = "SELECT artifact_type, artifact_id, last_seq, last_operation, recorded_at, payload FROM paperhub_sync_artifacts ORDER BY last_seq"
        params = ()
    with self._connect() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
    return [
        {
            "artifact_type": row[0],
            "artifact_id": row[1],
            "last_seq": row[2],
            "last_operation": row[3],
            "recorded_at": row[4],
            "payload": json.loads(row[5]) if isinstance(row[5], str) else row[5],
        }
        for row in rows
    ]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_sync_pull.py::PostgresMetadataBackendPullTests -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add paperhub/sync_backend.py tests/test_sync_pull.py
git commit -m "feat: implement pull() in PostgresMetadataBackend"
```

---

## Task 5: Implement `fetch_blob()` in OssBlobBackend

**Files:**
- Modify: `paperhub/sync_backend.py:280-302` (OssBlobBackend class)

- [ ] **Step 1: Write the failing test**

In `tests/test_sync_pull.py`:

```python
def test_oss_blob_backend_fetch_blob_downloads_file(self):
    from paperhub.sync_backend import OssBlobBackend
    import oss2

    class MockBucket:
        def __init__(self):
            self.fetched = []
        def get_object_to_file(self, key, dest):
            self.fetched.append((key, dest))
            Path(dest).parent.mkdir(parents=True, exist_ok=True)
            Path(dest).write_bytes(b"mock content")

    backend = OssBlobBackend(
        endpoint="https://oss.example.com",
        bucket_name="test-bucket",
        access_key_id="test",
        access_key_secret="test",
        region="cn-beijing"
    )
    backend.bucket = MockBucket()

    dest = Path(tempfile.mktemp())
    result = backend.fetch_blob(blob_key="notes/paper1/reading.md", destination=dest)
    assert dest.exists()
    assert dest.read_bytes() == b"mock content"
    assert backend.bucket.fetched[0][0] == "notes/paper1/reading.md"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_sync_pull.py::OssBlobBackendFetchBlobTests -v`
Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

Add to `OssBlobBackend`:

```python
def fetch_blob(self, *, blob_key: str, destination: Path) -> dict[str, Any]:
    self.bucket.get_object_to_file(blob_key, str(destination))
    return self.status(prefix=blob_key.rsplit("/", 1)[0] + "/")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_sync_pull.py::OssBlobBackendFetchBlobTests -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add paperhub/sync_backend.py tests/test_sync_pull.py
git commit -m "feat: implement fetch_blob() in OssBlobBackend"
```

---

## Task 6: Add notes manifest to paper sync events and notes push

**Files:**
- Modify: `paperhub/workspace.py` — `_append_sync_event` call sites for paper operations, add `_push_notes_blobs()` method

**Key insight:** When `import_paper`, `organize_paper`, `read_paper`, `modify_tags` emit paper events, the payload needs to include `notes: { filename: { content_hash, size } }`. Note content itself goes to OSS as separate blobs. Also add `last_pulled_at` to cursor.json.

**Changes to existing paper-emitting operations:**

In `_append_sync_event` for `paper.upserted` (line 251-261), add notes manifest to payload. Similarly for `paper.organized`, `paper.tags.updated`, `paper.read.updated`.

**New method `_build_notes_manifest()`** — computes `{ filename: { content_hash, size } }` for all `*.md` files in `paper_dir/notes/`:

```python
def _build_notes_manifest(self, paper_dir: Path) -> dict[str, dict[str, Any]]:
    import hashlib
    manifest = {}
    notes_dir = paper_dir / "notes"
    if not notes_dir.exists():
        return manifest
    for note_path in notes_dir.glob("*.md"):
        content = note_path.read_bytes()
        size = len(content)
        digest = hashlib.sha256(content).hexdigest()
        manifest[note_path.name] = {"content_hash": f"sha256:{digest}", "size": size}
    return manifest
```

**New method `_push_notes_blobs()`** — pushes note files to OSS (similar to `_push_hydrated_blobs`):

```python
def _push_notes_blobs(self, adapters: SyncAdapters, paper_id: str, paper_dir: Path) -> dict[str, Any]:
    manifest = self._build_notes_manifest(paper_dir)
    successes = []
    failures = []
    for filename, info in manifest.items():
        blob_key = f"notes/{paper_id}/{filename}"
        local_path = paper_dir / "notes" / filename
        if not local_path.exists():
            continue
        try:
            adapters.blobs.mirror_file(
                blob_key=blob_key,
                source_path=local_path,
                metadata={
                    "paper_id": paper_id,
                    "filename": filename,
                    "content_hash": info["content_hash"],
                    "mirrored_at": utc_now(),
                },
            )
            successes.append(filename)
        except Exception as exc:
            failures.append({"filename": filename, "error": str(exc)})
    return {"successes": successes, "failures": failures}
```

**Update cursor.json schema** — add `last_pulled_at: str` field.

**Update `_append_sync_event` payload for paper artifacts** to include:
```python
"notes": self._build_notes_manifest(paths.paper_dir)
```

- [ ] **Step 1: Write the failing test**

```python
def test_build_notes_manifest_computes_hash_and_size(self):
    root = Path(tempfile.mkdtemp())
    ws = Workspace(root)
    ws.init("test")
    paper_dir = root / "library" / "papers" / "testpaper"
    notes_dir = paper_dir / "notes"
    notes_dir.mkdir(parents=True)
    (notes_dir / "reading.md").write_bytes(b"# Notes\nContent")
    manifest = ws._build_notes_manifest(paper_dir)
    assert "reading.md" in manifest
    assert manifest["reading.md"]["size"] == 14
    assert manifest["reading.md"]["content_hash"].startswith("sha256:")

def test_paper_sync_event_includes_notes_manifest(self):
    ws = Workspace(Path(tempfile.mkdtemp()))
    ws.init("test")
    # After import, the sync event for paper should include notes
    ws.import_paper(url=None, title="Notes Test", bibtex=SAMPLE_BIBTEX, project=None, tags=[], download_pdf=False)
    entries = ws._load_sync_entries()
    paper_event = next(e for e in entries if e["artifact_type"] == "paper")
    assert "notes" in paper_event["payload"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_sync_pull.py::NotesManifestTests -v`
Expected: FAIL — `_build_notes_manifest` doesn't exist yet

- [ ] **Step 3: Write minimal implementation**

Implement `_build_notes_manifest`, `_push_notes_blobs`, update `_append_sync_event` payloads for paper operations, add `last_pulled_at` to cursor.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_sync_pull.py::NotesManifestTests -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add paperhub/workspace.py tests/test_sync_pull.py
git commit -m "feat: include notes manifest in paper sync events and add notes push"
```

---

## Task 7: Add `pull_sync()` method to Workspace

**Files:**
- Modify: `paperhub/workspace.py` — add `pull_sync()` method

**Core algorithm:**

```python
def pull_sync(self, *, artifact_type: str | None = None, force: bool = False) -> dict[str, Any]:
    adapters = self._sync_adapters()
    artifacts = adapters.metadata.pull(artifact_type=artifact_type)

    # Order: workspace -> project -> paper -> membership
    ORDER = ["workspace", "project", "paper", "membership"]
    artifacts = sorted(artifacts, key=lambda a: ORDER.index(a["artifact_type"]) if a["artifact_type"] in ORDER else 999)

    pulled = []
    skipped = []
    errors = []

    for artifact in artifacts:
        atype = artifact["artifact_type"]
        aid = artifact["artifact_id"]
        remote_seq = artifact["last_seq"]

        try:
            if atype == "workspace":
                # Write workspace config from payload
                config = artifact["payload"]
                write_data(self.config_path, config)
                pulled.append(artifact)

            elif atype == "project":
                slug = aid
                project_dir = self.projects_dir / slug
                project_dir.mkdir(parents=True, exist_ok=True)
                write_data(project_dir / "project.yaml", artifact["payload"])
                (project_dir / "notes").mkdir(exist_ok=True)
                (project_dir / "exports").mkdir(exist_ok=True)
                pulled.append(artifact)

            elif atype == "paper":
                paper_id = aid
                paths = self.paper_paths(paper_id)
                local_seq = 0
                if paths.paper_manifest.exists():
                    local_manifest = read_data(paths.paper_manifest)
                    local_seq = local_manifest.get("sync", {}).get("revision", 0)

                if not force and local_seq >= remote_seq:
                    skipped.append(artifact)
                    continue

                # Write manifest
                manifest = artifact["payload"]
                write_data(paths.paper_manifest, manifest)
                # Write bib
                if manifest.get("provenance", {}).get("bibtex"):
                    paths.bibtex_path.write_text(manifest["provenance"]["bibtex"] + "\n", encoding="utf-8")
                # Create dirs
                for d in [paths.paper_dir, paths.pdf_dir, paths.notes_dir, paths.artifacts_dir]:
                    d.mkdir(parents=True, exist_ok=True)
                # Download notes from OSS
                notes = manifest.get("notes", {})
                for filename, info in notes.items():
                    local_path = paths.notes_dir / filename
                    local_hash = ""
                    if local_path.exists():
                        h = hashlib.sha256(local_path.read_bytes()).hexdigest()
                        local_hash = f"sha256:{h}"
                    if local_hash != info.get("content_hash"):
                        blob_key = f"notes/{paper_id}/{filename}"
                        try:
                            adapters.blobs.fetch_blob(blob_key=blob_key, destination=local_path)
                        except Exception as exc:
                            errors.append({"type": "note", "paper_id": paper_id, "filename": filename, "error": str(exc)})
                # Ensure default notes exist
                self._ensure_notes(paths)
                pulled.append(artifact)

            elif atype == "membership":
                parts = aid.split(":")
                project_slug = parts[0]
                paper_id = parts[1]
                project_dir = self.projects_dir / project_slug
                membership_path = project_dir / "membership.yaml"
                project_dir.mkdir(parents=True, exist_ok=True)
                write_data(membership_path, artifact["payload"])
                pulled.append(artifact)

        except Exception as exc:
            errors.append({"artifact": artifact, "error": str(exc)})

    # Update cursor last_pulled_at
    cursor = read_data(self.sync_cursor_path)
    cursor["last_pulled_at"] = utc_now()
    write_data(self.sync_cursor_path, cursor)

    return {
        "schema_version": 1,
        "pulled": len(pulled),
        "skipped": len(skipped),
        "errors": errors,
        "remote": {
            "metadata": adapters.metadata.status(),
            "blobs": adapters.blobs.status(),
        },
    }
```

- [ ] **Step 1: Write the failing test**

In `tests/test_sync_pull.py`:

```python
def test_pull_sync_overwrites_when_remote_newer(self):
    ws = Workspace(Path(tempfile.mkdtemp()))
    ws.init("test")
    paper_dir = ws.library_dir / "oldpaper"
    paper_dir.mkdir(parents=True)
    old_manifest = {"schema_version": 1, "paper_id": "oldpaper", "sync": {"revision": 1}, "title": "Old Title"}
    write_data(paper_dir / "paper.yaml", old_manifest)

    class FakeMetadataBackend:
        def pull(self, artifact_type=None):
            return [{
                "artifact_type": "paper",
                "artifact_id": "oldpaper",
                "last_seq": 5,
                "last_operation": "paper.upserted",
                "recorded_at": "2026-04-16T00:00:00Z",
                "payload": {"schema_version": 1, "paper_id": "oldpaper", "sync": {"revision": 5}, "title": "New Title", "notes": {}}
            }]
        def status(self):
            return {}
    class FakeBlobBackend:
        def fetch_blob(self, *, blob_key, destination):
            return {}
        def status(self):
            return {}

    with mock.patch.object(ws, "_sync_adapters", return_value=SyncAdapters(metadata=FakeMetadataBackend(), blobs=FakeBlobBackend())):
        result = ws.pull_sync()
    assert result["pulled"] == 1
    manifest = read_data(paper_dir / "paper.yaml")
    assert manifest["title"] == "New Title"
    assert manifest["sync"]["revision"] == 5

def test_pull_sync_skips_when_local_newer(self):
    ws = Workspace(Path(tempfile.mkdtemp()))
    ws.init("test")
    paper_dir = ws.library_dir / "newerpaper"
    paper_dir.mkdir(parents=True)
    old_manifest = {"schema_version": 1, "paper_id": "newerpaper", "sync": {"revision": 10}, "title": "Local Title"}
    write_data(paper_dir / "paper.yaml", old_manifest)

    class FakeMetadataBackend:
        def pull(self, artifact_type=None):
            return [{
                "artifact_type": "paper",
                "artifact_id": "newerpaper",
                "last_seq": 5,
                "last_operation": "paper.upserted",
                "recorded_at": "2026-04-16T00:00:00Z",
                "payload": {"schema_version": 1, "paper_id": "newerpaper", "sync": {"revision": 5}, "title": "Remote Title", "notes": {}}
            }]
        def status(self):
            return {}
    class FakeBlobBackend:
        def fetch_blob(self, *, blob_key, destination):
            return {}
        def status(self):
            return {}

    with mock.patch.object(ws, "_sync_adapters", return_value=SyncAdapters(metadata=FakeMetadataBackend(), blobs=FakeBlobBackend())):
        result = ws.pull_sync()
    assert result["skipped"] == 1
    manifest = read_data(paper_dir / "paper.yaml")
    assert manifest["title"] == "Local Title"

def test_pull_sync_respects_force_flag(self):
    ws = Workspace(Path(tempfile.mkdtemp()))
    ws.init("test")
    paper_dir = ws.library_dir / "forcepaper"
    paper_dir.mkdir(parents=True)
    old_manifest = {"schema_version": 1, "paper_id": "forcepaper", "sync": {"revision": 10}, "title": "Local Title"}
    write_data(paper_dir / "paper.yaml", old_manifest)

    class FakeMetadataBackend:
        def pull(self, artifact_type=None):
            return [{
                "artifact_type": "paper", "artifact_id": "forcepaper",
                "last_seq": 5, "last_operation": "paper.upserted",
                "recorded_at": "2026-04-16T00:00:00Z",
                "payload": {"schema_version": 1, "paper_id": "forcepaper", "sync": {"revision": 5}, "title": "Remote Title", "notes": {}}
            }]
        def status(self):
            return {}
    class FakeBlobBackend:
        def fetch_blob(self, *, blob_key, destination): return {}
        def status(self): return {}

    with mock.patch.object(ws, "_sync_adapters", return_value=SyncAdapters(metadata=FakeMetadataBackend(), blobs=FakeBlobBackend())):
        result = ws.pull_sync(force=True)
    assert result["pulled"] == 1
    manifest = read_data(paper_dir / "paper.yaml")
    assert manifest["title"] == "Remote Title"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_sync_pull.py::WorkspacePullSyncTests -v`
Expected: FAIL — `pull_sync` method doesn't exist

- [ ] **Step 3: Write minimal implementation**

Add `pull_sync()` method to `Workspace` class. Import `hashlib` at top of file if not already present.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_sync_pull.py::WorkspacePullSyncTests -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add paperhub/workspace.py tests/test_sync_pull.py
git commit -m "feat: add pull_sync() method to Workspace"
```

---

## Task 8: Add `sync-pull` CLI command

**Files:**
- Modify: `paperhub/cli.py:67-94` (add subparser and handler)

- [ ] **Step 1: Write the failing test**

In `tests/test_cli.py` (add new test):

```python
def test_sync_pull_command(self):
    with tempfile.TemporaryDirectory() as tempdir:
        workspace = Path(tempdir)
        self.assertEqual(self.run_cli(["init", "--workspace", str(workspace), "--name", "Pull Test"]), 0)
        self.assertEqual(self.run_cli(["sync-pull", "--workspace", str(workspace)]), 0)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_cli.py::CliSyncPullTests -v`
Expected: FAIL — argument parser doesn't know `sync-pull`

- [ ] **Step 3: Write minimal implementation**

In `paperhub/cli.py`, add to `build_parser()`:

```python
sync_pull = subparsers.add_parser("sync-pull")
sync_pull.add_argument("--workspace", required=True)
sync_pull.add_argument("--force", action="store_true")
sync_pull.add_argument("--artifact-type")
```

In `main()`:

```python
if args.command == "sync-pull":
    print(json.dumps(workspace.pull_sync(force=args.force, artifact_type=args.artifact_type), indent=2))
    return 0
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_cli.py::CliSyncPullTests -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add paperhub/cli.py tests/test_cli.py
git commit -m "feat: add sync-pull CLI command"
```

---

## Task 9: Write integration tests for sync-pull

**Files:**
- Create: `tests/test_sync_pull_integration.py`

- [ ] **Step 1: Write integration tests**

```python
from __future__ import annotations
import tempfile, unittest
from pathlib import Path
from unittest import mock
from paperhub.workspace import Workspace
from paperhub.sync_backend import SyncAdapters, PostgresMetadataBackend, OssBlobBackend

@unittest.skip("Requires real PostgreSQL — run manually or with testcontainer")
class SyncPullIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.workspace = Workspace(self.root)
        self.workspace.init("Integration Test")

    def tearDown(self):
        self.tempdir.cleanup()

    def test_pull_reconstructs_full_workspace_from_empty(self):
        # Requires a seeded PostgreSQL instance with known artifacts
        pg_backend = PostgresMetadataBackend(dsn="postgresql://user:pass@localhost/paperhub_test")
        # Use a real OSS or mock
        adapters = SyncAdapters(metadata=pg_backend, blobs=MockOssBlobBackend())
        with mock.patch.object(self.workspace, "_sync_adapters", return_value=adapters):
            result = self.workspace.pull_sync()
        assert result["pulled"] > 0
        assert (self.root / "library" / "papers").exists()
```

Also test partial pull (partially seeded workspace), OSS 404 handling, artifact ordering.

- [ ] **Step 2: Run tests**

Run: `pytest tests/test_sync_pull_integration.py -v`
Expected: PASS (or SKIP with note about PostgreSQL requirement)

- [ ] **Step 3: Commit**

```bash
git add tests/test_sync_pull_integration.py
git commit -m "test: add sync-pull integration tests"
```

---

## Task 10: Update paperhub-sync skill documentation

**Files:**
- Modify: `skills/paperhub-sync/SKILL.md`

Add pull section:

```markdown
### Pull changes

```bash
paperhub sync-pull --workspace <workspace-path>
paperhub sync-pull --workspace <workspace-path> --force
paperhub sync-pull --workspace <workspace-path> --artifact-type paper
```

Pull bootstraps the local workspace from the remote backends (PostgreSQL + OSS). It fetches artifacts from `paperhub_sync_artifacts` and reconstructs local `paper.yaml`, `project.yaml`, `membership.yaml`, and note files.

Use `--force` to overwrite local artifacts even if remote is not newer. Use `--artifact-type` to limit pull to a specific type.
```

- [ ] **Commit**

```bash
git add skills/paperhub-sync/SKILL.md
git commit -m "docs: update paperhub-sync skill with pull command"
```

---

## Spec Coverage Check

| Spec Section | Task |
|---|---|
| CLI command | Task 8 |
| Data flow | Task 7 |
| Schema changes (notes in paper payload) | Task 6 |
| Adapter protocol changes | Task 1 |
| Error handling | Task 7 (in `pull_sync()`) |
| Cursor `last_pulled_at` | Task 7 |
| Push notes to OSS | Task 6 |
| Integration tests | Task 9 |
| Skill docs | Task 10 |

All spec sections are covered.
