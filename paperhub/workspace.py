from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .bibtex import format_bibtex, slugify, stable_paper_id
from .formats import read_data, write_data
from .providers import download_file, resolve_source
from .runtime import load_runtime_env
from .sync_backend import FileBlobBackend, FileMetadataBackend, OssBlobBackend, PostgresMetadataBackend, SyncAdapters


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class PaperPaths:
    paper_dir: Path
    paper_manifest: Path
    bibtex_path: Path
    pdf_dir: Path
    pdf_path: Path
    notes_dir: Path
    artifacts_dir: Path


class Workspace:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.config_path = root / "paperhub.yaml"
        self.library_dir = root / "library" / "papers"
        self.projects_dir = root / "projects"
        self.exports_dir = root / "exports" / "bib"
        self.taxonomy_dir = root / "taxonomy"
        self.device_dir = root / ".paperhub" / "device"
        self.cache_dir = root / ".paperhub" / "cache"
        self.remote_dir = root / ".paperhub" / "remote"
        self.sync_queue_path = self.device_dir / "sync" / "queue.jsonl"
        self.sync_cursor_path = self.device_dir / "sync" / "cursor.json"
        self.retry_state_path = self.device_dir / "sync" / "retry-state.json"

    def init(self, name: str) -> dict[str, Any]:
        for path in [
            self.library_dir,
            self.projects_dir,
            self.exports_dir,
            self.taxonomy_dir,
            self.device_dir / "sync" / "conflicts",
            self.device_dir / "hydration",
            self.cache_dir / "provider-cache",
            self.cache_dir / "extracted-text",
            self.cache_dir / "fingerprints",
            self.cache_dir / "logs",
            self.remote_dir,
            self.root / ".paperhub" / "templates",
        ]:
            path.mkdir(parents=True, exist_ok=True)
        config = {
            "schema_version": 1,
            "workspace_name": name,
            "created_at": utc_now(),
            "sync": {
                "mode": "app-managed",
                "metadata_backend": "postgres",
                "object_store": "s3-compatible",
                "github_transport": False,
                "mock_metadata_backend": "file",
                "mock_blob_backend": "file",
                "mock_remote_dir": str(self.remote_dir.relative_to(self.root)),
            },
            "pdf_policy": {
                "hydration": "on-demand",
                "pin_projects": [],
                "pin_papers": [],
            },
        }
        write_data(self.config_path, config)
        write_data(self.taxonomy_dir / "tags.yaml", {"schema_version": 1, "aliases": {}})
        write_data(self.taxonomy_dir / "paper-types.yaml", {"schema_version": 1, "types": ["paper", "survey", "benchmark", "thesis", "other"]})
        write_data(self.device_dir / "hydration" / "registry.json", {"schema_version": 1, "papers": {}})
        self.sync_queue_path.write_text("", encoding="utf-8")
        write_data(self.sync_cursor_path, {"schema_version": 1, "cursor": None, "acked_seq": 0, "next_seq": 1, "acked_at": ""})
        write_data(self.retry_state_path, {"schema_version": 1, "events": {}})
        self._append_sync_event(
            operation="workspace.initialized",
            artifact_type="workspace",
            artifact_id=name,
            payload={"workspace_name": name},
        )
        return config

    def require_initialized(self) -> None:
        if not self.config_path.exists():
            raise FileNotFoundError(f"Workspace is not initialized at {self.root}")

    def _workspace_name(self) -> str:
        """Return the workspace name from config."""
        return read_data(self.config_path).get("workspace_name", "")

    def _build_paper_payload(self, manifest: dict[str, Any], **overrides: Any) -> dict[str, Any]:
        """Build a full paper event payload from manifest, with optional overrides.

        Always includes complete paper fields so PostgreSQL upsert never overwrites
        data with partial payloads.
        """
        payload = {k: v for k, v in manifest.items() if k != "sync"}
        payload["workspace_name"] = self._workspace_name()
        payload.update(overrides)
        return payload

    def create_project(self, project_slug: str) -> Path:
        self.require_initialized()
        project_dir = self.projects_dir / slugify(project_slug)
        (project_dir / "notes").mkdir(parents=True, exist_ok=True)
        (project_dir / "exports").mkdir(parents=True, exist_ok=True)
        project_manifest_path = project_dir / "project.yaml"
        created = False
        if not project_manifest_path.exists():
            write_data(
                project_manifest_path,
                {
                    "schema_version": 1,
                    "project": slugify(project_slug),
                    "created_at": utc_now(),
                    "description": "",
                    "default_tags": [],
                },
            )
            created = True
        membership_path = project_dir / "membership.yaml"
        if not membership_path.exists():
            write_data(membership_path, {"schema_version": 1, "project": slugify(project_slug), "papers": []})
            created = True
        overview = project_dir / "notes" / "overview.md"
        if not overview.exists():
            overview.write_text("# Project Overview\n\n", encoding="utf-8")
        if created:
            self._append_sync_event(
                operation="project.created",
                artifact_type="project",
                artifact_id=slugify(project_slug),
                payload={"path": str(project_dir.relative_to(self.root))},
            )
        return project_dir

    def delete_project(self, project_slug: str) -> None:
        """Delete a project and all its contents."""
        self.require_initialized()
        project_dir = self.projects_dir / slugify(project_slug)
        if not project_dir.exists():
            raise FileNotFoundError(f"Project not found: {project_slug}")

        # Remove project directory
        import shutil
        shutil.rmtree(project_dir)

        # Append sync event
        self._append_sync_event(
            operation="project.deleted",
            artifact_type="project",
            artifact_id=slugify(project_slug),
            payload={"deleted_at": utc_now()},
        )

    def paper_paths(self, paper_id: str) -> PaperPaths:
        paper_dir = self.library_dir / paper_id
        return PaperPaths(
            paper_dir=paper_dir,
            paper_manifest=paper_dir / "paper.yaml",
            bibtex_path=paper_dir / "source.bib",
            pdf_dir=paper_dir / "pdf",
            pdf_path=paper_dir / "pdf" / "paper.pdf",
            notes_dir=paper_dir / "notes",
            artifacts_dir=paper_dir / "artifacts",
        )

    def import_paper(
        self,
        *,
        url: str | None,
        title: str | None,
        bibtex: str | None,
        project: str | None,
        tags: list[str],
        download_pdf: bool,
    ) -> dict[str, Any]:
        self.require_initialized()
        source = resolve_source(url=url, title=title, bibtex=bibtex)
        paper_id = stable_paper_id(source["title"], source["authors"], source["year"], source["identifiers"])
        slug = slugify(source["title"])
        paths = self.paper_paths(paper_id)
        for path in [paths.paper_dir, paths.pdf_dir, paths.notes_dir, paths.artifacts_dir]:
            path.mkdir(parents=True, exist_ok=True)
        existing = read_data(paths.paper_manifest) if paths.paper_manifest.exists() else None
        existing_pdf = (existing or {}).get("pdf", {})
        pdf_source_url = source["pdf_url"] or existing_pdf.get("source_url", "")
        pdf_present = paths.pdf_path.exists()
        if pdf_present:
            pdf_state = {
                "content_hash": existing_pdf.get("content_hash", ""),
                "provider": source["provider"],
                "source_url": pdf_source_url,
                "local_presence": "present",
                "availability": "hydrated-local",
                "hydration_state": "hydrated",
                "remote_blob": {
                    "enabled": bool(pdf_source_url) or existing_pdf.get("remote_blob", {}).get("enabled", False),
                    "key": existing_pdf.get("remote_blob", {}).get("key", ""),
                    "etag": existing_pdf.get("remote_blob", {}).get("etag", ""),
                },
                "fetched_at": existing_pdf.get("fetched_at", ""),
            }
        else:
            pdf_state = {
                "content_hash": "",
                "provider": source["provider"],
                "source_url": pdf_source_url,
                "local_presence": "absent",
                "availability": "metadata-only" if not pdf_source_url else "remote-available",
                "hydration_state": "dehydrated",
                "remote_blob": {
                    "enabled": bool(pdf_source_url) or existing_pdf.get("remote_blob", {}).get("enabled", False),
                    "key": existing_pdf.get("remote_blob", {}).get("key", ""),
                    "etag": existing_pdf.get("remote_blob", {}).get("etag", ""),
                },
                "fetched_at": "",
            }
        manifest = {
            "schema_version": 1,
            "paper_id": paper_id,
            "slug": slug,
            "title": source["title"],
            "authors": source["authors"],
            "year": source["year"],
            "abstract": source["abstract"],
            "venue": existing["venue"] if existing else "",
            "identifiers": source["identifiers"],
            "urls": {
                "landing": source["url"],
                "pdf_source": source["pdf_url"],
            },
            "tags": sorted(set((existing or {}).get("tags", []) + tags)),
            "type": (existing or {}).get("type", "paper"),
            "status": (existing or {}).get("status", {"reading": "unread", "organization": "inbox"}),
            "projects": sorted(set((existing or {}).get("projects", []) + ([slugify(project)] if project else []))),
            "files": {
                "bib": "source.bib",
                "pdf_local": "pdf/paper.pdf",
                "notes_dir": "notes",
            },
            "pdf": pdf_state,
            "provenance": {
                "imported_via": source["provider"],
                "imported_at": utc_now(),
                "import_query": title or url or "",
            },
            "sync": {
                "revision": (existing or {}).get("sync", {}).get("revision", 0) + 1,
                "updated_at": utc_now(),
            },
            "derived": {
                "text_extracted": False,
                "summary_present": (existing or {}).get("derived", {}).get("summary_present", False),
                "last_read_at": (existing or {}).get("derived", {}).get("last_read_at", ""),
            },
        }
        write_data(paths.paper_manifest, manifest)
        if source["bibtex"]:
            paths.bibtex_path.write_text(source["bibtex"].strip() + "\n", encoding="utf-8")
        elif not paths.bibtex_path.exists():
            paths.bibtex_path.write_text("", encoding="utf-8")
        self._ensure_notes(paths)
        if project:
            self.add_to_project(paper_id, project)
            manifest = read_data(paths.paper_manifest)
        if download_pdf and source["pdf_url"]:
            self.set_pdf_state(paper_id, action="hydrate")
            manifest = read_data(paths.paper_manifest)
        # Include full manifest minus sync field (sync info comes from event itself)
        manifest_payload = {k: v for k, v in manifest.items() if k != "sync"}
        manifest_payload["workspace_name"] = self._workspace_name()
        manifest_payload["notes"] = self._build_notes_manifest(paper_id)
        self._append_sync_event(
            operation="paper.upserted",
            artifact_type="paper",
            artifact_id=paper_id,
            payload=manifest_payload,
        )
        return manifest

    def _ensure_notes(self, paths: PaperPaths) -> None:
        defaults = {
            "inbox.md": "# Inbox Notes\n\n",
            "reading-3pass.md": "# Three-Pass Reading\n\n## Pass 1\n\n## Pass 2\n\n## Pass 3\n\n",
            "annotations.md": "# Annotations\n\n",
            "artifacts/summary.md": "# Summary\n\n",
        }
        # All notes go in notes_dir, not at paper root
        for relpath, content in defaults.items():
            target = paths.notes_dir / relpath
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                target.write_text(content, encoding="utf-8")

    def _build_notes_manifest(self, paper_id: str) -> dict[str, dict[str, Any]]:
        """Build a manifest of *.md note files under library/papers/{paper_id}/notes/."""
        paths = self.paper_paths(paper_id)
        manifest: dict[str, dict[str, Any]] = {}
        if not paths.notes_dir.exists():
            return manifest
        for note_path in paths.notes_dir.glob("*.md"):
            digest = hashlib.sha256(note_path.read_bytes()).hexdigest()
            manifest[note_path.name] = {
                "content_hash": f"sha256:{digest}",
                "size": note_path.stat().st_size,
            }
        return manifest

    def add_to_project(self, paper_id: str, project_slug: str, *, project_tags: list[str] | None = None) -> None:
        project_dir = self.create_project(project_slug)
        membership_path = project_dir / "membership.yaml"
        membership = read_data(membership_path)
        project_slug = slugify(project_slug)
        for item in membership["papers"]:
            membership_changed = False
            if item["paper_id"] == paper_id:
                if project_tags:
                    item["tags_local"] = sorted(set(item.get("tags_local", []) + project_tags))
                    membership_changed = True
                if membership_changed:
                    write_data(membership_path, membership)
                    self._append_sync_event(
                        operation="project.membership.updated",
                        artifact_type="membership",
                        artifact_id=f"{project_slug}:{paper_id}",
                        payload={"project": project_slug, "paper_id": paper_id, "tags_local": item.get("tags_local", [])},
                    )
                self._sync_project_reference(paper_id, project_slug)
                return
        membership["papers"].append(
            {
                "paper_id": paper_id,
                "role": "core",
                "order": len(membership["papers"]) + 1,
                "added_at": utc_now(),
                "tags_local": sorted(set(project_tags or [])),
                "note": "",
            }
        )
        write_data(membership_path, membership)
        self._append_sync_event(
            operation="project.membership.updated",
            artifact_type="membership",
            artifact_id=f"{project_slug}:{paper_id}",
            payload={"project": project_slug, "paper_id": paper_id, "tags_local": membership["papers"][-1]["tags_local"]},
        )
        self._sync_project_reference(paper_id, project_slug)

    def _sync_project_reference(self, paper_id: str, project_slug: str) -> None:
        manifest_path = self.paper_paths(paper_id).paper_manifest
        manifest = read_data(manifest_path)
        projects = sorted(set(manifest.get("projects", []) + [project_slug]))
        if projects == manifest.get("projects", []):
            return
        manifest["projects"] = projects
        manifest["sync"]["revision"] += 1
        manifest["sync"]["updated_at"] = utc_now()
        write_data(manifest_path, manifest)
        self._append_sync_event(
            operation="paper.projects.updated",
            artifact_type="paper",
            artifact_id=paper_id,
            payload=self._build_paper_payload(manifest),
        )

    def remove_from_project(self, paper_id: str, project_slug: str) -> None:
        project_dir = self.projects_dir / slugify(project_slug)
        membership_path = project_dir / "membership.yaml"
        membership = read_data(membership_path)
        membership["papers"] = [item for item in membership["papers"] if item["paper_id"] != paper_id]
        write_data(membership_path, membership)
        project_slug = slugify(project_slug)
        self._append_sync_event(
            operation="project.membership.removed",
            artifact_type="membership",
            artifact_id=f"{project_slug}:{paper_id}",
            payload={"project": project_slug, "paper_id": paper_id},
        )
        manifest = read_data(self.paper_paths(paper_id).paper_manifest)
        manifest["projects"] = [project for project in manifest.get("projects", []) if project != project_slug]
        manifest["sync"]["revision"] += 1
        manifest["sync"]["updated_at"] = utc_now()
        write_data(self.paper_paths(paper_id).paper_manifest, manifest)
        self._append_sync_event(
            operation="paper.projects.updated",
            artifact_type="paper",
            artifact_id=paper_id,
            payload=self._build_paper_payload(manifest),
        )

    def add_project_note(self, project_slug: str, note_name: str, content: str) -> Path:
        """Add or overwrite a markdown note in a project."""
        project_dir = self.projects_dir / slugify(project_slug)
        if not project_dir.exists():
            raise FileNotFoundError(f"Project {project_slug} does not exist")
        notes_dir = project_dir / "notes"
        notes_dir.mkdir(exist_ok=True)
        slugified_name = slugify(note_name)
        note_path = notes_dir / f"{slugified_name}.md"
        note_path.write_text(content, encoding="utf-8")
        self._append_sync_event(
            operation="project.note.created",
            artifact_type="note",
            artifact_id=f"{slugify(project_slug)}:{slugified_name}",
            payload={"project": slugify(project_slug), "note_name": slugified_name, "size": len(content)},
        )
        return note_path

    def list_project_notes(self, project_slug: str) -> list[dict[str, Any]]:
        """List all notes in a project (excludes overview.md)."""
        project_dir = self.projects_dir / slugify(project_slug)
        notes_dir = project_dir / "notes"
        if not notes_dir.exists():
            return []
        notes = []
        for note_path in sorted(notes_dir.glob("*.md")):
            if note_path.name == "overview.md":
                continue
            stat = note_path.stat()
            notes.append({
                "name": note_path.stem,
                "path": str(note_path.relative_to(self.root)),
                "size": stat.st_size,
                "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            })
        return notes

    def delete_project_note(self, project_slug: str, note_name: str) -> None:
        """Delete a note from a project."""
        project_dir = self.projects_dir / slugify(project_slug)
        slugified_name = slugify(note_name)
        note_path = project_dir / "notes" / f"{slugified_name}.md"
        if not note_path.exists():
            raise FileNotFoundError(f"Note {note_name} does not exist in project {project_slug}")
        note_path.unlink()
        self._append_sync_event(
            operation="project.note.deleted",
            artifact_type="note",
            artifact_id=f"{slugify(project_slug)}:{slugified_name}",
            payload={"project": slugify(project_slug), "note_name": slugified_name},
        )

    def modify_tags(
        self,
        *,
        paper_id: str,
        add: list[str],
        remove: list[str],
        project: str | None,
    ) -> dict[str, Any]:
        if project:
            membership = read_data((self.projects_dir / slugify(project) / "membership.yaml"))
            for item in membership["papers"]:
                if item["paper_id"] == paper_id:
                    current = set(item.get("tags_local", []))
                    current.update(add)
                    current.difference_update(remove)
                    item["tags_local"] = sorted(current)
                    write_data((self.projects_dir / slugify(project) / "membership.yaml"), membership)
                    self._append_sync_event(
                        operation="project.tags.updated",
                        artifact_type="membership",
                        artifact_id=f"{slugify(project)}:{paper_id}",
                        payload={"project": slugify(project), "paper_id": paper_id, "tags_local": item["tags_local"]},
                    )
                    return item
            raise KeyError(f"{paper_id} is not in project {project}")
        manifest_path = self.paper_paths(paper_id).paper_manifest
        manifest = read_data(manifest_path)
        current = set(manifest.get("tags", []))
        current.update(add)
        current.difference_update(remove)
        manifest["tags"] = sorted(current)
        manifest["sync"]["revision"] += 1
        manifest["sync"]["updated_at"] = utc_now()
        write_data(manifest_path, manifest)
        self._append_sync_event(
            operation="paper.tags.updated",
            artifact_type="paper",
            artifact_id=paper_id,
            payload=self._build_paper_payload(manifest),
        )
        return manifest

    def organize_paper(
        self,
        *,
        paper_id: str,
        add_projects: list[str],
        remove_projects: list[str],
        reading_status: str | None,
        organization_status: str | None,
        paper_type: str | None,
        pdf_action: str,
    ) -> dict[str, Any]:
        manifest_path = self.paper_paths(paper_id).paper_manifest
        manifest = read_data(manifest_path)
        for project in add_projects:
            self.add_to_project(paper_id, project)
        for project in remove_projects:
            self.remove_from_project(paper_id, project)
        manifest = read_data(manifest_path)
        if reading_status:
            manifest["status"]["reading"] = reading_status
        if organization_status:
            manifest["status"]["organization"] = organization_status
        if paper_type:
            manifest["type"] = paper_type
        write_data(manifest_path, manifest)
        if pdf_action != "none":
            self.set_pdf_state(paper_id, action=pdf_action)
            manifest = read_data(manifest_path)
        manifest["sync"]["revision"] += 1
        manifest["sync"]["updated_at"] = utc_now()
        write_data(manifest_path, manifest)
        self._append_sync_event(
            operation="paper.organized",
            artifact_type="paper",
            artifact_id=paper_id,
            payload=self._build_paper_payload(manifest),
        )
        return manifest

    def set_pdf_state(self, paper_id: str, *, action: str) -> dict[str, Any]:
        paths = self.paper_paths(paper_id)
        manifest = read_data(paths.paper_manifest)
        registry_path = self.device_dir / "hydration" / "registry.json"
        registry = read_data(registry_path)
        if action == "hydrate":
            pdf_url = manifest["pdf"].get("source_url")
            if not pdf_url:
                manifest["pdf"]["availability"] = "metadata-only"
                manifest["pdf"]["hydration_state"] = "failed"
            else:
                paths.pdf_dir.mkdir(parents=True, exist_ok=True)
                download_file(pdf_url, str(paths.pdf_path))
                digest = hashlib.sha256(paths.pdf_path.read_bytes()).hexdigest()
                manifest["pdf"]["content_hash"] = f"sha256:{digest}"
                manifest["pdf"]["local_presence"] = "present"
                manifest["pdf"]["availability"] = "hydrated-local"
                manifest["pdf"]["hydration_state"] = "hydrated"
                manifest["pdf"]["fetched_at"] = utc_now()
                manifest["pdf"]["remote_blob"]["enabled"] = True
                manifest["pdf"]["remote_blob"]["key"] = f"papers/{paper_id}/{digest}.pdf"
                manifest["pdf"]["remote_blob"]["etag"] = digest
                registry["papers"][paper_id] = {
                    "local_path": str(paths.pdf_path.relative_to(self.root)),
                    "content_hash": manifest["pdf"]["content_hash"],
                    "hydrated_at": manifest["pdf"]["fetched_at"],
                    "blob_key": manifest["pdf"]["remote_blob"]["key"],
                }
        elif action == "dehydrate":
            if paths.pdf_path.exists():
                paths.pdf_path.unlink()
            if paths.pdf_dir.exists() and not any(paths.pdf_dir.iterdir()):
                shutil.rmtree(paths.pdf_dir)
            manifest["pdf"]["local_presence"] = "absent"
            manifest["pdf"]["availability"] = "remote-available" if manifest["pdf"].get("source_url") else "metadata-only"
            manifest["pdf"]["hydration_state"] = "dehydrated"
            registry["papers"].pop(paper_id, None)
        else:
            raise ValueError("pdf action must be hydrate or dehydrate")
        write_data(paths.paper_manifest, manifest)
        write_data(registry_path, registry)
        self._append_sync_event(
            operation=f"pdf.{action}d",
            artifact_type="pdf",
            artifact_id=paper_id,
            payload={
                "availability": manifest["pdf"]["availability"],
                "local_presence": manifest["pdf"]["local_presence"],
                "content_hash": manifest["pdf"]["content_hash"],
            },
        )
        return manifest

    def read_paper(self, paper_id: str, mode: str) -> Path:
        manifest = read_data(self.paper_paths(paper_id).paper_manifest)
        note_path = self.paper_paths(paper_id).notes_dir / "reading-3pass.md"
        existing = note_path.read_text(encoding="utf-8") if note_path.exists() else ""
        header = [
            "# Three-Pass Reading",
            "",
            f"- Title: {manifest['title']}",
            f"- Authors: {', '.join(manifest['authors'])}",
            f"- Year: {manifest['year']}",
            f"- PDF availability: {manifest['pdf']['availability']}",
            "",
        ]
        sections = {
            "pass1": "## Pass 1\n\n- Problem:\n- Contribution:\n- Relevance:\n",
            "pass2": "## Pass 2\n\n- Method:\n- Assumptions:\n- Strengths:\n- Weaknesses:\n",
            "pass3": "## Pass 3\n\n- Detailed reconstruction:\n- Open questions:\n- Follow-up experiments:\n",
        }
        if mode == "full":
            selected = "\n".join(sections.values())
        else:
            selected = sections[mode]
        content = "\n".join(header) + "\n" + selected
        if existing.strip():
            note_path.write_text(existing.rstrip() + "\n\n" + content, encoding="utf-8")
        else:
            note_path.write_text(content, encoding="utf-8")
        summary_path = self.paper_paths(paper_id).artifacts_dir / "summary.md"
        if not summary_path.exists():
            summary_path.write_text("# Summary\n\n", encoding="utf-8")
        manifest["derived"]["summary_present"] = True
        manifest["derived"]["last_read_at"] = utc_now()
        manifest["sync"]["revision"] += 1
        manifest["sync"]["updated_at"] = utc_now()
        write_data(self.paper_paths(paper_id).paper_manifest, manifest)
        # Include full manifest (minus sync block) in read events so PostgreSQL
        # upsert doesn't overwrite paper fields with partial data
        manifest_payload = {k: v for k, v in manifest.items() if k != "sync"}
        manifest_payload["workspace_name"] = self._workspace_name()
        manifest_payload["notes"] = self._build_notes_manifest(paper_id)
        self._append_sync_event(
            operation="paper.read.updated",
            artifact_type="paper",
            artifact_id=paper_id,
            payload=manifest_payload,
        )
        return note_path

    def modify_paper_note(self, paper_id: str, filename: str, content: str) -> None:
        """Modify a paper note and trigger sync."""
        self.require_initialized()
        paths = self.paper_paths(paper_id)
        if not paths.paper_manifest.exists():
            raise FileNotFoundError(f"Paper not found: {paper_id}")
        if not filename.endswith(".md") or ".." in filename or "/" in filename:
            raise ValueError("Invalid filename")

        # Write the note
        note_path = paths.notes_dir / filename
        note_path.write_text(content, encoding="utf-8")

        # Update paper manifest sync revision
        manifest = read_data(paths.paper_manifest)
        manifest["sync"]["revision"] += 1
        manifest["sync"]["updated_at"] = utc_now()
        write_data(paths.paper_manifest, manifest)

        # Append sync event with updated notes manifest
        manifest_payload = {k: v for k, v in manifest.items() if k != "sync"}
        manifest_payload["workspace_name"] = self._workspace_name()
        manifest_payload["notes"] = self._build_notes_manifest(paper_id)
        self._append_sync_event(
            operation="paper.note.updated",
            artifact_type="paper",
            artifact_id=paper_id,
            payload=manifest_payload,
        )

    def list_papers(self, *, project: str | None = None) -> list[dict[str, Any]]:
        """List papers, optionally filtered by project membership."""
        self.require_initialized()
        manifests = []
        for manifest_path in sorted(self.library_dir.glob("*/paper.yaml")):
            item = read_data(manifest_path)
            if project:
                if slugify(project) not in item.get("projects", []):
                    continue
            manifests.append(item)
        return manifests

    def search_papers(self, *, query: str | None, tag: str | None, project: str | None) -> list[dict[str, Any]]:
        manifests = self.list_papers()
        if project:
            project_slug = slugify(project)
            manifests = [item for item in manifests if project_slug in item.get("projects", [])]
        if tag:
            manifests = [item for item in manifests if tag in item.get("tags", []) or self._paper_in_project_tag(item["paper_id"], tag)]
        if query:
            needle = query.lower()
            manifests = [item for item in manifests if self._matches(item, needle)]
        results = []
        for item in manifests:
            results.append(
                {
                    "paper_id": item["paper_id"],
                    "title": item["title"],
                    "projects": item.get("projects", []),
                    "tags": item.get("tags", []),
                    "availability": item["pdf"]["availability"],
                    "path": str(self.paper_paths(item["paper_id"]).paper_dir.relative_to(self.root)),
                }
            )
        return results

    def _paper_in_project_tag(self, paper_id: str, tag: str) -> bool:
        for membership_path in self.projects_dir.glob("*/membership.yaml"):
            membership = read_data(membership_path)
            for item in membership["papers"]:
                if item["paper_id"] == paper_id and tag in item.get("tags_local", []):
                    return True
        return False

    def _matches(self, manifest: dict[str, Any], needle: str) -> bool:
        text_parts = [
            manifest.get("title", ""),
            " ".join(manifest.get("authors", [])),
            manifest.get("abstract", ""),
            " ".join(manifest.get("tags", [])),
            " ".join(manifest.get("projects", [])),
        ]
        note_dir = self.paper_paths(manifest["paper_id"]).notes_dir
        if note_dir.exists():
            for note_path in note_dir.glob("*.md"):
                text_parts.append(note_path.read_text(encoding="utf-8"))
        return needle in "\n".join(text_parts).lower()

    def extract_bib(self, *, project: str | None, paper_id: str | None, output_name: str | None = None) -> Path:
        # Note: Only reads source.bib from paper directories.
        # Project notes (in projects/<slug>/notes/) are NOT included in BibTeX exports.
        if paper_id:
            paper_ids = [paper_id]
            default_name = paper_id
        elif project:
            project_slug = slugify(project)
            membership = read_data(self.projects_dir / project_slug / "membership.yaml")
            paper_ids = [item["paper_id"] for item in membership["papers"]]
            default_name = project_slug
        else:
            paper_ids = [item["paper_id"] for item in self.list_papers()]
            default_name = "all"
        entries = []
        for current_paper_id in paper_ids:
            bib_path = self.paper_paths(current_paper_id).bibtex_path
            if bib_path.exists():
                raw = bib_path.read_text(encoding="utf-8").strip()
                if raw:
                    entries.append(raw)
        export_stem = output_name or default_name
        if Path(export_stem).name != export_stem or export_stem in {".", ".."}:
            raise ValueError("output_name must stay within exports/bib")
        output_path = self.exports_dir / f"{export_stem}.bib"
        output_path.write_text(format_bibtex(entries), encoding="utf-8")
        return output_path

    def sync_status(self) -> dict[str, Any]:
        entries = self._load_sync_entries()
        cursor = read_data(self.sync_cursor_path)
        pending = self._pending_entries(entries)
        hydration = read_data(self.device_dir / "hydration" / "registry.json")
        retry_state = read_data(self.retry_state_path)
        return {
            "schema_version": 1,
            "cursor": cursor,
            "pending_count": len(pending),
            "pending_operations": pending,
            "hydrated_papers": sorted(hydration.get("papers", {}).keys()),
            "retry_state": retry_state,
        }

    def push_sync(self, *, limit: int | None = None) -> dict[str, Any]:
        pending = self.sync_status()["pending_operations"]
        if limit is not None:
            pending = pending[:limit]
        return self._push_entries(pending)

    def sync_conflicts(self) -> dict[str, Any]:
        retry_state = read_data(self.retry_state_path)
        conflict_dir = self.device_dir / "sync" / "conflicts"
        files = sorted(conflict_dir.glob("seq-*.json"))
        conflicts = [read_data(path) for path in files]
        return {
            "schema_version": 1,
            "count": len(conflicts),
            "conflicts": conflicts,
            "retry_state": retry_state,
        }

    def sync_retry(self, *, seq: int | None = None, limit: int | None = None, max_retries: int = 3) -> dict[str, Any]:
        retry_state = read_data(self.retry_state_path)
        pending_by_seq = {entry["seq"]: entry for entry in self.sync_status()["pending_operations"]}
        selected: list[dict[str, Any]] = []
        for key, info in sorted(retry_state.get("events", {}).items(), key=lambda item: int(item[0])):
            current_seq = int(key)
            if seq is not None and current_seq != seq:
                continue
            if seq is None and info.get("retries", 0) >= max_retries:
                continue
            entry = pending_by_seq.get(current_seq)
            if entry is not None:
                selected.append(entry)
        if limit is not None:
            selected = selected[:limit]
        return self._push_entries(selected)

    def sync_repair(self, *, seq: int, strategy: str = "skip") -> dict[str, Any]:
        retry_state = read_data(self.retry_state_path)
        key = str(seq)
        if strategy == "skip":
            resolved = retry_state.setdefault("resolved", {})
            resolved[key] = {"strategy": "skip", "resolved_at": utc_now()}
        retry_state.get("events", {}).pop(key, None)
        write_data(self.retry_state_path, retry_state)
        conflict_path = self.device_dir / "sync" / "conflicts" / f"seq-{seq}.json"
        if conflict_path.exists():
            conflict_path.unlink()
        return {
            "schema_version": 1,
            "seq": seq,
            "strategy": strategy,
            "local": self.sync_status(),
        }

    def pull_sync(self, *, artifact_type: str | None = None, force: bool = False) -> dict[str, Any]:
        adapters = self._sync_adapters()
        remote_artifacts = adapters.metadata.pull(artifact_type=artifact_type)

        # Get local workspace name for filtering
        config = read_data(self.config_path)
        local_workspace = config.get("workspace_name", "")

        # Order: workspace → project → paper → membership (dependency order)
        ORDER = ["workspace", "project", "paper", "membership"]
        by_type: dict[str, list[dict[str, Any]]] = {t: [] for t in ORDER}
        for artifact in remote_artifacts:
            t = artifact.get("artifact_type")
            if t not in by_type:
                continue
            # Filter: only this workspace's workspace artifact
            if t == "workspace" and artifact["artifact_id"] != local_workspace:
                continue
            # Filter: paper artifacts must belong to this workspace
            if t == "paper" and artifact.get("payload", {}).get("workspace_name") != local_workspace:
                continue
            by_type[t].append(artifact)
        sorted_artifacts: list[dict[str, Any]] = []
        for t in ORDER:
            sorted_artifacts.extend(sorted(by_type[t], key=lambda a: a["last_seq"]))

        pulled: dict[str, int] = {t: 0 for t in ORDER}
        skipped: dict[str, int] = {t: 0 for t in ORDER}
        errors: list[dict[str, Any]] = []
        pulled_paper_ids: set[str] = set()  # track for membership filtering

        for artifact in sorted_artifacts:
            t = artifact["artifact_type"]
            aid = artifact["artifact_id"]
            did_pull = False
            try:
                if t == "workspace":
                    self._pull_workspace_artifact(artifact, force)
                    did_pull = True
                elif t == "project":
                    did_pull = self._pull_project_artifact(artifact, force)
                elif t == "paper":
                    did_pull = self._pull_paper_artifact(artifact, adapters, force)
                    if did_pull:
                        pulled_paper_ids.add(aid)
                elif t == "membership":
                    # Memberships are handled in second pass — skip here
                    did_pull = False
                if did_pull:
                    pulled[t] += 1
                else:
                    skipped[t] += 1
            except Exception as exc:
                errors.append({"artifact_type": t, "artifact_id": aid, "error": str(exc)})

        # Second pass: process memberships (now with full pulled_paper_ids)
        for artifact in sorted_artifacts:
            if artifact["artifact_type"] != "membership":
                continue
            aid = artifact["artifact_id"]
            did_pull = False
            try:
                if ":" in aid:
                    _, paper_id = aid.split(":", 1)
                    if paper_id in pulled_paper_ids:
                        did_pull = self._pull_membership_artifact(artifact, force)
                if did_pull:
                    pulled["membership"] += 1
                else:
                    skipped["membership"] += 1
            except Exception as exc:
                errors.append({"artifact_type": "membership", "artifact_id": aid, "error": str(exc)})

        cursor = read_data(self.sync_cursor_path)
        last_pulled_at = utc_now()
        cursor["last_pulled_at"] = last_pulled_at
        write_data(self.sync_cursor_path, cursor)

        return {
            "schema_version": 1,
            "pulled": pulled,
            "skipped": skipped,
            "errors": errors,
            "last_pulled_at": last_pulled_at,
            "remote": adapters.metadata.status(),
        }

    def _pull_workspace_artifact(self, artifact: dict[str, Any], force: bool) -> None:
        # Workspace is informational; nothing to write locally
        pass  # always "pulled" (no-op)

    def _pull_project_artifact(self, artifact: dict[str, Any], force: bool) -> bool:
        aid = artifact["artifact_id"]
        project_dir = self.projects_dir / aid
        project_dir.mkdir(parents=True, exist_ok=True)
        (project_dir / "notes").mkdir(parents=True, exist_ok=True)
        (project_dir / "exports").mkdir(parents=True, exist_ok=True)
        payload = artifact.get("payload", {})
        project_manifest_path = project_dir / "project.yaml"
        existing = read_data(project_manifest_path) if project_manifest_path.exists() else None
        local_rev = existing.get("sync", {}).get("revision", 0) if existing else 0
        if force or artifact["last_seq"] > local_rev:
            write_data(project_manifest_path, {
                "schema_version": 1,
                "project": aid,
                "created_at": payload.get("created_at", artifact["recorded_at"]),
                "description": payload.get("description", ""),
                "default_tags": payload.get("default_tags", []),
                "sync": {"revision": artifact["last_seq"], "updated_at": artifact["recorded_at"]},
            })
            return True
        return False

    def _pull_paper_artifact(self, artifact: dict[str, Any], adapters: SyncAdapters, force: bool) -> bool:
        aid = artifact["artifact_id"]
        payload = artifact.get("payload", {})
        paths = self.paper_paths(aid)
        for path in [paths.paper_dir, paths.pdf_dir, paths.notes_dir, paths.artifacts_dir]:
            path.mkdir(parents=True, exist_ok=True)
        existing = read_data(paths.paper_manifest) if paths.paper_manifest.exists() else None
        local_rev = existing.get("sync", {}).get("revision", 0) if existing else 0
        if not force and artifact["last_seq"] <= local_rev:
            return False
        # Write paper.yaml from remote payload
        write_data(paths.paper_manifest, {
            "schema_version": 1,
            "paper_id": aid,
            "slug": payload.get("slug", aid),
            "title": payload.get("title", ""),
            "authors": payload.get("authors", []),
            "year": payload.get("year", ""),
            "abstract": payload.get("abstract", ""),
            "venue": payload.get("venue", ""),
            "identifiers": payload.get("identifiers", {}),
            "urls": payload.get("urls", {}),
            "tags": payload.get("tags", []),
            "type": payload.get("type", "paper"),
            "status": payload.get("status", {"reading": "unread", "organization": "inbox"}),
            "projects": payload.get("projects", []),
            "files": {"bib": "source.bib", "pdf_local": "pdf/paper.pdf", "notes_dir": "notes"},
            "pdf": payload.get("pdf", {"availability": "metadata-only", "hydration_state": "dehydrated"}),
            "provenance": payload.get("provenance", {}),
            "sync": {"revision": artifact["last_seq"], "updated_at": artifact["recorded_at"]},
            "derived": payload.get("derived", {"text_extracted": False}),
        })
        # Write source.bib
        if payload.get("bibtex"):
            paths.bibtex_path.write_text(payload["bibtex"].strip() + "\n", encoding="utf-8")
        # Fetch note blobs from OSS
        notes = payload.get("notes", {})
        for filename, info in notes.items():
            note_dest = paths.notes_dir / filename
            if note_dest.exists():
                continue  # Don't overwrite local changes
            blob_key = f"notes/{aid}/{filename}"
            try:
                adapters.blobs.fetch_blob(blob_key=blob_key, destination=note_dest)
            except Exception:
                pass  # Skip on 404, log warning
        # Ensure default notes exist (without overwriting)
        self._ensure_notes(paths)
        return True

    def _pull_membership_artifact(self, artifact: dict[str, Any], force: bool) -> bool:
        aid = artifact["artifact_id"]  # format: "project_slug:paper_id"
        if ":" not in aid:
            return False
        project_slug, paper_id = aid.split(":", 1)
        payload = artifact.get("payload", {})
        project_dir = self.projects_dir / slugify(project_slug)
        project_dir.mkdir(parents=True, exist_ok=True)
        membership_path = project_dir / "membership.yaml"
        existing = read_data(membership_path) if membership_path.exists() else None
        local_rev = existing.get("sync", {}).get("revision", 0) if existing else 0
        if not force and artifact["last_seq"] <= local_rev:
            return False
        write_data(membership_path, {
            "schema_version": 1,
            "project": slugify(project_slug),
            "papers": payload.get("papers", []),
            "sync": {"revision": artifact["last_seq"], "updated_at": artifact["recorded_at"]},
        })
        return True

    def _push_entries(self, pending: list[dict[str, Any]]) -> dict[str, Any]:
        adapters = self._sync_adapters()
        metadata_result = adapters.metadata.push(pending)
        blob_result = self._push_hydrated_blobs(adapters)
        # Push note blobs for any paper in the pending entries
        for entry in pending:
            if entry["artifact_type"] == "paper":
                self._push_notes_blobs(adapters, entry["artifact_id"])
        for seq in metadata_result["success_seqs"]:
            self._clear_retry(seq)
        blocked_blob_ids = {failure["artifact_id"] for failure in blob_result["failures"]}
        for failure in metadata_result["failures"]:
            self._record_retry_failure(
                seq=failure["seq"],
                backend="metadata",
                error=failure["error"],
                artifact_type=failure["artifact_type"],
                artifact_id=failure["artifact_id"],
            )
        for entry in pending:
            if entry["artifact_type"] == "pdf" and entry["artifact_id"] in blocked_blob_ids:
                self._record_retry_failure(
                    seq=entry["seq"],
                    backend="blob",
                    error=self._blob_failure_message(blob_result["failures"], entry["artifact_id"]),
                    artifact_type=entry["artifact_type"],
                    artifact_id=entry["artifact_id"],
                )
        ack_upto = self._highest_contiguous_success(pending, set(metadata_result["success_seqs"]), blocked_blob_ids)
        if ack_upto is not None:
            self.ack_sync(upto_seq=ack_upto)
        return {
            "schema_version": 1,
            "pushed": len(metadata_result["success_seqs"]),
            "failed": len(metadata_result["failures"]) + len(blob_result["failures"]),
            "last_pushed_seq": ack_upto if ack_upto is not None else self.sync_status()["cursor"]["acked_seq"],
            "remote": {
                "metadata": metadata_result["status"],
                "blobs": blob_result["status"],
            },
            "failures": {
                "metadata": metadata_result["failures"],
                "blobs": blob_result["failures"],
            },
            "local": self.sync_status(),
        }

    def remote_status(self) -> dict[str, Any]:
        adapters = self._sync_adapters()
        return {
            "schema_version": 1,
            "metadata": adapters.metadata.status(),
            "blobs": adapters.blobs.status(),
        }

    def ack_sync(self, *, upto_seq: int | None = None, all_pending: bool = False) -> dict[str, Any]:
        entries = self._load_sync_entries()
        cursor = read_data(self.sync_cursor_path)
        acked_seq = cursor.get("acked_seq", 0)
        if all_pending and entries:
            acked_seq = entries[-1]["seq"]
        elif upto_seq is not None:
            acked_seq = max(acked_seq, upto_seq)
        cursor["acked_seq"] = acked_seq
        cursor["cursor"] = f"seq:{acked_seq}" if acked_seq else None
        cursor["acked_at"] = utc_now() if acked_seq else ""
        write_data(self.sync_cursor_path, cursor)
        return self.sync_status()

    def _sync_adapters(self) -> SyncAdapters:
        config = read_data(self.config_path)
        env = load_runtime_env(self.root)
        mode = env.get("PAPERHUB_SYNC_BACKEND_MODE", "auto")
        if self._should_use_real_backends(env, mode):
            return SyncAdapters(
                metadata=PostgresMetadataBackend(self._postgres_dsn(env)),
                blobs=OssBlobBackend(
                    endpoint=env["OSS_ENDPOINT"],
                    bucket_name=env["OSS_BUCKET"],
                    access_key_id=env["OSS_ACCESS_KEY_ID"],
                    access_key_secret=env["OSS_ACCESS_KEY_SECRET"],
                    region=env["OSS_REGION"],
                ),
            )
        remote_path = config.get("sync", {}).get("mock_remote_dir", str(self.remote_dir.relative_to(self.root)))
        root = self.root / remote_path
        return SyncAdapters(metadata=FileMetadataBackend(root / "metadata"), blobs=FileBlobBackend(root / "blobs"))

    def _should_use_real_backends(self, env: dict[str, str], mode: str) -> bool:
        if mode == "mock":
            return False
        required = [
            "PAPERHUB_PG_HOST",
            "PAPERHUB_PG_PORT",
            "PAPERHUB_PG_DB",
            "PAPERHUB_PG_USER",
            "PAPERHUB_PG_PASSWORD",
            "OSS_ENDPOINT",
            "OSS_BUCKET",
            "OSS_ACCESS_KEY_ID",
            "OSS_ACCESS_KEY_SECRET",
            "OSS_REGION",
        ]
        present = all(env.get(name) for name in required)
        return mode == "real" or present

    def _postgres_dsn(self, env: dict[str, str]) -> str:
        sslmode = env.get("PAPERHUB_PG_SSLMODE", "disable")
        return (
            f"host={env['PAPERHUB_PG_HOST']} "
            f"port={env['PAPERHUB_PG_PORT']} "
            f"dbname={env['PAPERHUB_PG_DB']} "
            f"user={env['PAPERHUB_PG_USER']} "
            f"password={env['PAPERHUB_PG_PASSWORD']} "
            f"sslmode={sslmode}"
        )

    def _push_hydrated_blobs(self, adapters: SyncAdapters) -> dict[str, Any]:
        registry = read_data(self.device_dir / "hydration" / "registry.json")
        successes: list[str] = []
        failures: list[dict[str, Any]] = []
        for paper_id, record in registry.get("papers", {}).items():
            local_path = self.root / record["local_path"]
            manifest = read_data(self.paper_paths(paper_id).paper_manifest)
            blob_key = record.get("blob_key") or manifest["pdf"]["remote_blob"].get("key")
            if not blob_key or not local_path.exists():
                continue
            try:
                adapters.blobs.mirror_file(
                    blob_key=blob_key,
                    source_path=local_path,
                    metadata={
                        "paper_id": paper_id,
                        "content_hash": record.get("content_hash", ""),
                        "mirrored_at": utc_now(),
                    },
                )
                successes.append(paper_id)
            except Exception as exc:
                failures.append(
                    {
                        "artifact_id": paper_id,
                        "blob_key": blob_key,
                        "error": str(exc),
                    }
                )
        return {"success_ids": successes, "failures": failures, "status": adapters.blobs.status()}

    def _push_notes_blobs(self, adapters: SyncAdapters, paper_id: str) -> dict[str, Any]:
        """Push *.md note files to OSS as blobs."""
        notes_manifest = self._build_notes_manifest(paper_id)
        successes: list[str] = []
        failures: list[dict[str, Any]] = []
        paths = self.paper_paths(paper_id)
        for filename, info in notes_manifest.items():
            note_path = paths.notes_dir / filename
            blob_key = f"notes/{paper_id}/{filename}"
            try:
                adapters.blobs.mirror_file(
                    blob_key=blob_key,
                    source_path=note_path,
                    metadata={
                        "paper_id": paper_id,
                        "content_hash": info["content_hash"],
                        "size": info["size"],
                        "mirrored_at": utc_now(),
                    },
                )
                successes.append(filename)
            except Exception as exc:
                failures.append({"filename": filename, "blob_key": blob_key, "error": str(exc)})
        return {"success_names": successes, "failures": failures, "status": adapters.blobs.status()}

    def _load_sync_entries(self) -> list[dict[str, Any]]:
        if not self.sync_queue_path.exists():
            return []
        entries = []
        for line in self.sync_queue_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                entries.append(json.loads(line))
        return entries

    def _pending_entries(self, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cursor = read_data(self.sync_cursor_path)
        retry_state = read_data(self.retry_state_path)
        resolved = {int(key) for key in retry_state.get("resolved", {}).keys()}
        return [entry for entry in entries if entry["seq"] > cursor.get("acked_seq", 0) and entry["seq"] not in resolved]

    def _append_sync_event(
        self,
        *,
        operation: str,
        artifact_type: str,
        artifact_id: str,
        payload: dict[str, Any],
    ) -> None:
        if not self.sync_cursor_path.exists():
            return
        cursor = read_data(self.sync_cursor_path)
        event = {
            "schema_version": 1,
            "seq": cursor.get("next_seq", 1),
            "recorded_at": utc_now(),
            "operation": operation,
            "artifact_type": artifact_type,
            "artifact_id": artifact_id,
            "payload": payload,
        }
        with self.sync_queue_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, sort_keys=True) + "\n")
        cursor["next_seq"] = event["seq"] + 1
        write_data(self.sync_cursor_path, cursor)

    def _record_retry_failure(
        self,
        *,
        seq: int,
        backend: str,
        error: str,
        artifact_type: str,
        artifact_id: str,
    ) -> None:
        retry_state = read_data(self.retry_state_path)
        key = str(seq)
        current = retry_state["events"].get(
            key,
            {
                "retries": 0,
                "backend": backend,
                "last_error": "",
                "artifact_type": artifact_type,
                "artifact_id": artifact_id,
                "last_failed_at": "",
            },
        )
        current["retries"] += 1
        current["backend"] = backend
        current["last_error"] = error
        current["artifact_type"] = artifact_type
        current["artifact_id"] = artifact_id
        current["last_failed_at"] = utc_now()
        retry_state["events"][key] = current
        write_data(self.retry_state_path, retry_state)
        write_data(
            self.device_dir / "sync" / "conflicts" / f"seq-{seq}.json",
            {
                "schema_version": 1,
                "seq": seq,
                "backend": backend,
                "artifact_type": artifact_type,
                "artifact_id": artifact_id,
                "error": error,
                "recorded_at": current["last_failed_at"],
                "retries": current["retries"],
            },
        )

    def _clear_retry(self, seq: int) -> None:
        retry_state = read_data(self.retry_state_path)
        key = str(seq)
        if key in retry_state["events"]:
            retry_state["events"].pop(key, None)
            write_data(self.retry_state_path, retry_state)
        conflict_path = self.device_dir / "sync" / "conflicts" / f"seq-{seq}.json"
        if conflict_path.exists():
            conflict_path.unlink()

    def _highest_contiguous_success(
        self,
        pending: list[dict[str, Any]],
        success_seqs: set[int],
        blocked_blob_ids: set[str],
    ) -> int | None:
        if not pending:
            return None
        ack_upto: int | None = None
        for entry in pending:
            seq = entry["seq"]
            if seq not in success_seqs:
                break
            if entry["artifact_type"] == "pdf" and entry["artifact_id"] in blocked_blob_ids:
                break
            ack_upto = seq
        return ack_upto

    def _blob_failure_message(self, failures: list[dict[str, Any]], artifact_id: str) -> str:
        for failure in failures:
            if failure["artifact_id"] == artifact_id:
                return failure["error"]
        return "unknown blob push failure"
