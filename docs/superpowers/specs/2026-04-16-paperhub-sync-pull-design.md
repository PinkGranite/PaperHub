# PaperHub Sync-Pull Design

## Overview

Add a `paperhub sync-pull` command that bootstraps a new or empty workspace from an existing remote PaperHub backend (PostgreSQL + OSS). Pull is symmetric with the existing push — push sends local events to remote, pull receives remote artifacts and reconstructs local state.

## CLI

```
paperhub sync-pull --workspace <path> [--force] [--artifact-type <type>]
```

- `--workspace` (required): Path to the workspace
- `--force`: Overwrite local artifacts even if remote seq is same or lower
- `--artifact-type`: Limit pull to specific types: `workspace`, `project`, `paper`, `membership` (default: all)

## Data Flow

1. **Fetch artifact list** from `paperhub_sync_artifacts` (or filtered by `--artifact-type`)
2. **Order artifacts** by dependency: `workspace → project → paper → membership`
3. **For each artifact, compare local vs remote:**
   - Load existing local file (paper.yaml, project.yaml, membership.yaml)
   - Compare `sync.revision` (local) vs `last_seq` (remote)
   - If remote `last_seq > local`, pull it; otherwise keep local
4. **Pull paper artifact:**
   - Write `paper.yaml` from remote payload
   - Write `source.bib`
   - For each note file in `payload.notes`, compare content hash with local; if different, download from OSS and write to `library/papers/{paper_id}/notes/{filename}`
   - Call `_ensure_notes()` to ensure all default files exist (without overwriting existing content from remote)
5. **Pull project artifact:** Write `projects/{slug}/project.yaml`, create directories
6. **Pull membership artifact:** Write `projects/{slug}/membership.yaml`
7. **Update cursor:** Set `last_pulled_at` in `cursor.json` (do NOT emit events to local queue — pulled artifacts are authoritative)

## Schema Changes

### OSS Notes Structure

```
notes/{paper_id}/{filename}   # e.g., notes/abc123/reading-3pass.md
```

### Extended Paper Artifact Payload

```json
{
  "revision": 5,
  "provider": "arxiv",
  "availability": "remote-available",
  "projects": ["my-project"],
  "notes": {
    "reading-3pass.md": {
      "content_hash": "sha256:abc123...",
      "size": 2048
    },
    "annotations.md": {
      "content_hash": "sha256:def456...",
      "size": 512
    }
  }
}
```

Only text files (`*.md`) under `notes/` are synced. Binary files (images in notes) are out of scope.

### On Push Changes

The payload for `paper.upserted`, `paper.organized`, etc. gains a `notes` key with the notes manifest (filename → content hash + size). Note content is pushed to OSS as separate blobs.

## Adapter Protocol Changes

Add `pull()` method to `MetadataBackend` and `BlobBackend` protocols:

```python
class MetadataBackend(Protocol):
    def push(self, entries: list[dict[str, Any]]) -> dict[str, Any]:
        ...

    def pull(self, artifact_type: str | None = None) -> list[dict[str, Any]]:
        ...

    def status(self) -> dict[str, Any]:
        ...
```

```python
class BlobBackend(Protocol):
    def mirror_file(self, *, blob_key: str, source_path: Path, metadata: dict[str, Any]) -> dict[str, Any]:
        ...

    def fetch_blob(self, *, blob_key: str, destination: Path) -> dict[str, Any]:
        ...

    def status(self) -> dict[str, Any]:
        ...
```

### `PostgresMetadataBackend.pull()`

```python
def pull(self, artifact_type: str | None = None) -> list[dict[str, Any]]:
    query = "SELECT artifact_type, artifact_id, last_seq, last_operation, recorded_at, payload FROM paperhub_sync_artifacts"
    if artifact_type:
        query += " WHERE artifact_type = %s"
        params = (artifact_type,)
    else:
        params = ()
    # ... execute, return list of artifact dicts
```

### `OssBlobBackend.fetch_blob()`

```python
def fetch_blob(self, *, blob_key: str, destination: Path) -> dict[str, Any]:
    self.bucket.get_object_to_file(blob_key, str(destination))
    return self.status()
```

## Error Handling

| Scenario | Behavior |
|---|---|
| OSS note not found (404) | Skip note, log warning, continue pull |
| Membership before paper | Order: workspace → project → paper → membership |
| Partial pull failure | Already-written files remain; cursor not updated; next pull retries |
| Local newer than remote | Keep local, log info: "Skipped {type}/{id} — local is newer" |
| Remote artifact missing | Skip, log warning |

## Testing

**Unit tests (`tests/test_sync_pull.py`):**
- Seq comparison logic (remote newer, local newer, equal)
- Artifact ordering
- Conflict resolution (local wins vs remote wins)
- OSS 404 handling

**Integration tests (`tests/test_sync_pull_integration.py`):**
- Full pull from empty workspace
- Verify files reconstructed correctly
- Full pull from partially-seeded workspace

**Edge cases:**
- Pull with no remote artifacts — no-op
- Pull with local-only artifacts — keep local
- Pull with OSS note 404 — skip, log warning, continue
- Pull with membership before paper — order correctly
