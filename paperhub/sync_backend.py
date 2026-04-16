from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from .formats import read_data, write_data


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


@dataclass
class SyncAdapters:
    metadata: MetadataBackend
    blobs: BlobBackend


class FileMetadataBackend:
    """Development-only metadata backend that mirrors sync events into local files."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.events_path = root / "events.jsonl"
        self.state_path = root / "state.json"
        self.artifacts_dir = root / "artifacts"
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        if not self.events_path.exists():
            self.events_path.write_text("", encoding="utf-8")
        if not self.state_path.exists():
            write_data(
                self.state_path,
                {
                    "schema_version": 1,
                    "pushed_count": 0,
                    "last_seq": 0,
                    "last_pushed_at": "",
                    "artifact_counts": {},
                },
            )

    def push(self, entries: list[dict[str, Any]]) -> dict[str, Any]:
        if not entries:
            return {"success_seqs": [], "failures": [], "status": self.status()}
        state = read_data(self.state_path)
        with self.events_path.open("a", encoding="utf-8") as handle:
            for entry in entries:
                handle.write(json.dumps(entry, sort_keys=True) + "\n")
                artifact_file = self.artifacts_dir / f"{entry['artifact_type']}--{entry['artifact_id'].replace('/', '_').replace(':', '__')}.json"
                write_data(
                    artifact_file,
                    {
                        "schema_version": 1,
                        "artifact_type": entry["artifact_type"],
                        "artifact_id": entry["artifact_id"],
                        "last_operation": entry["operation"],
                        "last_seq": entry["seq"],
                        "recorded_at": entry["recorded_at"],
                        "payload": entry["payload"],
                    },
                )
                state["pushed_count"] += 1
                state["last_seq"] = max(state["last_seq"], entry["seq"])
                state["last_pushed_at"] = entry["recorded_at"]
                counts = state.setdefault("artifact_counts", {})
                counts[entry["artifact_type"]] = counts.get(entry["artifact_type"], 0) + 1
        write_data(self.state_path, state)
        return {
            "success_seqs": [entry["seq"] for entry in entries],
            "failures": [],
            "status": self.status(),
        }

    def status(self) -> dict[str, Any]:
        state = read_data(self.state_path)
        mirrored_artifacts = sorted(path.name for path in self.artifacts_dir.glob("*.json"))
        return {
            "schema_version": 1,
            "backend": "file-metadata",
            "root": str(self.root),
            "state": state,
            "mirrored_artifacts": mirrored_artifacts,
        }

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


class FileBlobBackend:
    """Development-only blob backend that mirrors hydrated files into local storage."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.state_path = root / "state.json"
        self.blobs_dir = root / "objects"
        self.blobs_dir.mkdir(parents=True, exist_ok=True)
        if not self.state_path.exists():
            write_data(
                self.state_path,
                {
                    "schema_version": 1,
                    "mirrored_count": 0,
                    "last_mirrored_at": "",
                    "keys": [],
                },
            )

    def mirror_file(self, *, blob_key: str, source_path: Path, metadata: dict[str, Any]) -> dict[str, Any]:
        destination = self.blobs_dir / blob_key
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, destination)
        descriptor = destination.with_suffix(destination.suffix + ".json")
        write_data(
            descriptor,
            {
                "schema_version": 1,
                "blob_key": blob_key,
                "source_path": str(source_path),
                "size": source_path.stat().st_size,
                "metadata": metadata,
            },
        )
        state = read_data(self.state_path)
        keys = set(state.get("keys", []))
        keys.add(blob_key)
        state["keys"] = sorted(keys)
        state["mirrored_count"] = len(state["keys"])
        state["last_mirrored_at"] = metadata.get("mirrored_at", "")
        write_data(self.state_path, state)
        return self.status()

    def status(self) -> dict[str, Any]:
        state = read_data(self.state_path)
        mirrored = sorted(str(path.relative_to(self.blobs_dir)) for path in self.blobs_dir.rglob("*") if path.is_file() and not path.name.endswith(".json"))
        return {
            "schema_version": 1,
            "backend": "file-blob",
            "root": str(self.root),
            "state": state,
            "mirrored_blobs": mirrored,
        }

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


class PostgresMetadataBackend:
    def __init__(self, dsn: str) -> None:
        import psycopg

        self.psycopg = psycopg
        self.dsn = dsn
        self._ensure_schema()

    def _connect(self):
        return self.psycopg.connect(self.dsn)

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS paperhub_sync_events (
                        seq BIGINT PRIMARY KEY,
                        recorded_at TIMESTAMPTZ NOT NULL,
                        operation TEXT NOT NULL,
                        artifact_type TEXT NOT NULL,
                        artifact_id TEXT NOT NULL,
                        payload JSONB NOT NULL
                    );
                    """
                )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS paperhub_sync_artifacts (
                        artifact_type TEXT NOT NULL,
                        artifact_id TEXT NOT NULL,
                        last_seq BIGINT NOT NULL,
                        last_operation TEXT NOT NULL,
                        recorded_at TIMESTAMPTZ NOT NULL,
                        payload JSONB NOT NULL,
                        PRIMARY KEY (artifact_type, artifact_id)
                    );
                    """
                )
            conn.commit()

    def push(self, entries: list[dict[str, Any]]) -> dict[str, Any]:
        if not entries:
            return {"success_seqs": [], "failures": [], "status": self.status()}
        success_seqs: list[int] = []
        failures: list[dict[str, Any]] = []
        with self._connect() as conn:
            for entry in entries:
                try:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO paperhub_sync_events (seq, recorded_at, operation, artifact_type, artifact_id, payload)
                            VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                            ON CONFLICT (seq) DO NOTHING
                            """,
                            (
                                entry["seq"],
                                entry["recorded_at"],
                                entry["operation"],
                                entry["artifact_type"],
                                entry["artifact_id"],
                                json.dumps(entry["payload"], sort_keys=True),
                            ),
                        )
                        cur.execute(
                            """
                            INSERT INTO paperhub_sync_artifacts (
                                artifact_type, artifact_id, last_seq, last_operation, recorded_at, payload
                            )
                            VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                            ON CONFLICT (artifact_type, artifact_id)
                            DO UPDATE SET
                                last_seq = EXCLUDED.last_seq,
                                last_operation = EXCLUDED.last_operation,
                                recorded_at = EXCLUDED.recorded_at,
                                payload = EXCLUDED.payload
                            WHERE paperhub_sync_artifacts.last_seq <= EXCLUDED.last_seq
                            """,
                            (
                                entry["artifact_type"],
                                entry["artifact_id"],
                                entry["seq"],
                                entry["operation"],
                                entry["recorded_at"],
                                json.dumps(entry["payload"], sort_keys=True),
                            ),
                        )
                    conn.commit()
                    success_seqs.append(entry["seq"])
                except Exception as exc:
                    conn.rollback()
                    failures.append(
                        {
                            "seq": entry["seq"],
                            "artifact_type": entry["artifact_type"],
                            "artifact_id": entry["artifact_id"],
                            "error": str(exc),
                        }
                    )
        return {
            "success_seqs": success_seqs,
            "failures": failures,
            "status": self.status(),
        }

    def status(self) -> dict[str, Any]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*), COALESCE(MAX(seq), 0) FROM paperhub_sync_events")
                event_count, last_seq = cur.fetchone()
                cur.execute("SELECT COUNT(*) FROM paperhub_sync_artifacts")
                artifact_count = cur.fetchone()[0]
        return {
            "schema_version": 1,
            "backend": "postgres",
            "state": {
                "event_count": event_count,
                "artifact_count": artifact_count,
                "last_seq": last_seq,
            },
        }

    def pull(self, artifact_type: str | None = None) -> list[dict[str, Any]]:
        if artifact_type:
            query = "SELECT artifact_type, artifact_id, last_seq, last_operation, recorded_at, payload FROM paperhub_sync_artifacts WHERE artifact_type = %s ORDER BY last_seq"
            params: tuple[str, ...] = (artifact_type,)
        else:
            query = "SELECT artifact_type, artifact_id, last_seq, last_operation, recorded_at, payload FROM paperhub_sync_artifacts ORDER BY last_seq"
            params = ()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(query, params)
                rows = cur.fetchall()

        def _fmt_datetime(value: Any) -> str:
            if isinstance(value, datetime):
                return value.isoformat().replace("+00:00", "Z")
            return str(value)

        return [
            {
                "artifact_type": row[0],
                "artifact_id": row[1],
                "last_seq": row[2],
                "last_operation": row[3],
                "recorded_at": _fmt_datetime(row[4]),
                "payload": json.loads(row[5]) if isinstance(row[5], str) else row[5],
            }
            for row in rows
        ]


class OssBlobBackend:
    def __init__(self, *, endpoint: str, bucket_name: str, access_key_id: str, access_key_secret: str, region: str) -> None:
        import oss2

        auth = oss2.Auth(access_key_id, access_key_secret)
        self.bucket = oss2.Bucket(auth, endpoint, bucket_name, region=region)
        self.bucket_name = bucket_name
        self.endpoint = endpoint

    def mirror_file(self, *, blob_key: str, source_path: Path, metadata: dict[str, Any]) -> dict[str, Any]:
        self.bucket.put_object_from_file(blob_key, str(source_path))
        self.bucket.put_object(f"{blob_key}.json", json.dumps(metadata, sort_keys=True).encode("utf-8"))
        return self.status(prefix=blob_key.rsplit("/", 1)[0] + "/")

    def status(self, prefix: str = "papers/") -> dict[str, Any]:
        listing = self.bucket.list_objects(prefix=prefix, max_keys=20)
        return {
            "schema_version": 1,
            "backend": "oss",
            "bucket": self.bucket_name,
            "endpoint": self.endpoint,
            "objects": [item.key for item in getattr(listing, "object_list", [])],
        }

    def fetch_blob(self, *, blob_key: str, destination: Path) -> dict[str, Any]:
        self.bucket.get_object_to_file(blob_key, str(destination))
        return self.status(prefix=blob_key.rsplit("/", 1)[0] + "/")
