"""API route handlers for PaperHub HUD."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from ..workspace import Workspace
from ..formats import read_data
from ..bibtex import slugify


def _json_response(data: dict[str, Any], status: int = 200) -> tuple[dict[str, Any], int]:
    return {"body": json.dumps(data), "content_type": "application/json"}, status


def _text_response(body: str, status: int = 200, content_type: str = "text/plain") -> tuple[dict[str, Any], int]:
    return {"body": body, "content_type": content_type}, status


def _error(message: str, status: int) -> tuple[dict[str, Any], int]:
    return _json_response({"error": message}, status)


# --- Papers ---


def list_papers(workspace: Workspace) -> tuple[dict[str, Any], int]:
    manifests = workspace.list_papers()
    papers = []
    for m in manifests:
        papers.append({
            "paper_id": m["paper_id"],
            "title": m["title"],
            "authors": m["authors"],
            "year": m["year"],
            "tags": m.get("tags", []),
            "projects": m.get("projects", []),
            "availability": m["pdf"]["availability"],
            "status": m.get("status", {}),
            "path": str(workspace.paper_paths(m["paper_id"]).paper_dir.relative_to(workspace.root)),
        })
    return _json_response({"schema_version": 1, "papers": papers})


def get_paper(workspace: Workspace, paper_id: str) -> tuple[dict[str, Any], int]:
    paths = workspace.paper_paths(paper_id)
    if not paths.paper_manifest.exists():
        return _error(f"Paper not found: {paper_id}", 404)
    manifest = read_data(paths.paper_manifest)
    # internal implementation detail
    manifest["notes_manifest"] = workspace._build_notes_manifest(paper_id)
    return _json_response({"schema_version": 1, "paper": manifest})


def get_note(workspace: Workspace, paper_id: str, filename: str) -> tuple[dict[str, Any], int]:
    paths = workspace.paper_paths(paper_id)
    if not filename.endswith(".md") or ".." in filename or "/" in filename:
        return _error("Invalid filename", 400)
    note_path = paths.notes_dir / filename
    if not note_path.exists():
        return _error(f"Note not found: {filename}", 404)
    content = note_path.read_text(encoding="utf-8")
    return _text_response(content, 200, "text/markdown; charset=utf-8")


def put_note(workspace: Workspace, paper_id: str, filename: str, body: str) -> tuple[dict[str, Any], int]:
    if not filename.endswith(".md") or ".." in filename or "/" in filename:
        return _error("Invalid filename", 400)
    try:
        workspace.modify_paper_note(paper_id, filename, body)
    except FileNotFoundError:
        return _error(f"Paper not found: {paper_id}", 404)
    except Exception as exc:
        return _error(f"Failed to write note: {exc}", 500)
    return _json_response({"schema_version": 1, "saved": True, "filename": filename})


def get_tags(workspace: Workspace, paper_id: str) -> tuple[dict[str, Any], int]:
    paths = workspace.paper_paths(paper_id)
    if not paths.paper_manifest.exists():
        return _error(f"Paper not found: {paper_id}", 404)
    manifest = read_data(paths.paper_manifest)
    return _json_response({"schema_version": 1, "tags": manifest.get("tags", [])})


def add_tag(workspace: Workspace, paper_id: str, tag: str) -> tuple[dict[str, Any], int]:
    if not tag or len(tag) > 50:
        return _error("Invalid tag", 400)
    try:
        result = workspace.modify_tags(paper_id=paper_id, add=[tag], remove=[], project=None)
    except KeyError:
        return _error(f"Paper not found: {paper_id}", 404)
    return _json_response({"schema_version": 1, "tags": result.get("tags", [])})


def remove_tag(workspace: Workspace, paper_id: str, tag: str) -> tuple[dict[str, Any], int]:
    tag = unquote(tag)
    try:
        result = workspace.modify_tags(paper_id=paper_id, add=[], remove=[tag], project=None)
    except KeyError:
        return _error(f"Paper not found: {paper_id}", 404)
    return _json_response({"schema_version": 1, "tags": result.get("tags", [])})


# --- Projects ---


def list_projects(workspace: Workspace) -> tuple[dict[str, Any], int]:
    projects = []
    if not workspace.projects_dir.exists():
        return _json_response({"schema_version": 1, "projects": projects})
    for project_dir in sorted(workspace.projects_dir.iterdir()):
        if not project_dir.is_dir():
            continue
        project_manifest = project_dir / "project.yaml"
        if project_manifest.exists():
            proj_data = read_data(project_manifest)
            projects.append({
                "slug": proj_data.get("project", project_dir.name),
                "description": proj_data.get("description", ""),
                "path": str(project_dir.relative_to(workspace.root)),
            })
    return _json_response({"schema_version": 1, "projects": projects})


def create_project(workspace: Workspace, body: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Create a new project."""
    name = body.get("name", "").strip()
    if not name:
        return _error("Project name is required", 400)
    if not name.replace("-", "").replace("_", "").isalnum():
        return _error("Project name must be alphanumeric (dashes and underscores allowed)", 400)
    try:
        path = workspace.create_project(name)
        return _json_response({"schema_version": 1, "success": True, "slug": name, "path": str(path)})
    except Exception as exc:
        return _error(f"Failed to create project: {exc}", 500)


def delete_project(workspace: Workspace, slug: str) -> tuple[dict[str, Any], int]:
    """Delete a project."""
    try:
        workspace.delete_project(slug)
        return _json_response({"schema_version": 1, "success": True, "slug": slug})
    except FileNotFoundError:
        return _error(f"Project not found: {slug}", 404)
    except Exception as exc:
        return _error(f"Failed to delete project: {exc}", 500)


def get_project_papers(workspace: Workspace, slug: str) -> tuple[dict[str, Any], int]:
    membership_path = workspace.projects_dir / slug / "membership.yaml"
    if not membership_path.exists():
        return _error(f"Project not found: {slug}", 404)
    membership = read_data(membership_path)
    paper_ids = [item["paper_id"] for item in membership.get("papers", [])]
    papers = []
    for pid in paper_ids:
        paths = workspace.paper_paths(pid)
        if paths.paper_manifest.exists():
            m = read_data(paths.paper_manifest)
            papers.append({
                "paper_id": m["paper_id"],
                "title": m["title"],
                "authors": m["authors"],
                "year": m["year"],
                "tags": m.get("tags", []),
                "availability": m["pdf"]["availability"],
            })
    return _json_response({"schema_version": 1, "papers": papers})


# --- Project Notes ---


def get_project_notes(workspace: Workspace, slug: str) -> tuple[dict[str, Any], int]:
    """List all notes in a project."""
    try:
        notes = workspace.list_project_notes(slug)
    except FileNotFoundError:
        return _error(f"Project not found: {slug}", 404)
    return _json_response({"schema_version": 1, "notes": notes})


def get_project_note(workspace: Workspace, slug: str, name: str) -> tuple[dict[str, Any], int]:
    """Get a specific note's content."""
    if not name.endswith(".md") or ".." in name or "/" in name:
        return _error("Invalid filename", 400)
    project_dir = workspace.projects_dir / slugify(slug)
    note_path = project_dir / "notes" / name
    if not note_path.exists():
        return _error(f"Note not found: {name}", 404)
    content = note_path.read_text(encoding="utf-8")
    return _text_response(content, 200, "text/markdown; charset=utf-8")


def put_project_note(workspace: Workspace, slug: str, name: str, body: str) -> tuple[dict[str, Any], int]:
    """Create or update a note."""
    # Strip .md extension since add_project_note adds it
    note_name = name[:-3] if name.endswith(".md") else name
    try:
        path = workspace.add_project_note(slug, note_name, body)
    except FileNotFoundError:
        return _error(f"Project not found: {slug}", 404)
    except Exception as exc:
        return _error(f"Failed to write note: {exc}", 500)
    return _json_response({"schema_version": 1, "saved": True, "path": str(path)})


def delete_project_note(workspace: Workspace, slug: str, name: str) -> tuple[dict[str, Any], int]:
    """Delete a note."""
    # Strip .md extension since delete_project_note adds it
    note_name = name[:-3] if name.endswith(".md") else name
    try:
        workspace.delete_project_note(slug, note_name)
    except FileNotFoundError as exc:
        return _error(str(exc), 404)
    except Exception as exc:
        return _error(f"Failed to delete note: {exc}", 500)
    return _json_response({"schema_version": 1, "deleted": True})


# --- Workspace ---


def workspace_info(workspace: Workspace) -> tuple[dict[str, Any], int]:
    config = read_data(workspace.config_path)
    return _json_response({
        "schema_version": 1,
        "workspace_name": config.get("workspace_name", ""),
        "workspace_root": str(workspace.root),
    })


def extract_bibtex(workspace: Workspace, project: str | None = None) -> tuple[dict[str, Any], int]:
    try:
        output_path = workspace.extract_bib(project=project, paper_id=None)
        with open(output_path, "rb") as f:
            content = f.read()
        b64 = base64.b64encode(content).decode("ascii")
        return _json_response({
            "schema_version": 1,
            "filename": output_path.name,
            "content": b64,
            "size": len(content),
        })
    except Exception as exc:
        return _error(f"Failed to extract BibTeX: {exc}", 500)


def serve_pdf(workspace: Workspace, paper_id: str, filename: str) -> tuple[dict[str, Any], int]:
    paths = workspace.paper_paths(paper_id)
    pdf_path = paths.pdf_path
    if not pdf_path.exists():
        return _error("PDF not found", 404)
    with open(pdf_path, "rb") as f:
        content = f.read()
    b64 = base64.b64encode(content).decode("ascii")
    return _json_response({
        "schema_version": 1,
        "filename": filename,
        "content": b64,
        "size": len(content),
    })


# --- Sync ---


def sync_status(workspace: Workspace) -> tuple[dict[str, Any], int]:
    try:
        result = workspace.sync_status()
        return _json_response({"schema_version": 1, **result})
    except Exception as exc:
        return _error(f"Failed to get sync status: {exc}", 500)


def sync_push(workspace: Workspace) -> tuple[dict[str, Any], int]:
    try:
        result = workspace.push_sync()
        return _json_response({"schema_version": 1, **result})
    except Exception as exc:
        return _error(f"Failed to push sync: {exc}", 500)


def sync_pull(workspace: Workspace) -> tuple[dict[str, Any], int]:
    try:
        result = workspace.pull_sync()
        return _json_response({"schema_version": 1, **result})
    except Exception as exc:
        return _error(f"Failed to pull sync: {exc}", 500)


# --- Workspace Setup ---


def workspace_status(workspace_root: Path) -> tuple[dict[str, Any], int]:
    """Get workspace initialization status."""
    ws = Workspace(workspace_root)
    initialized = ws.config_path.exists()
    if initialized:
        config = read_data(ws.config_path)
        return _json_response({
            "schema_version": 1,
            "initialized": True,
            "workspace_name": config.get("workspace_name", ""),
            "workspace_root": str(workspace_root),
        })
    else:
        return _json_response({
            "schema_version": 1,
            "initialized": False,
            "workspace_root": str(workspace_root),
        })


def workspaces_available() -> tuple[dict[str, Any], int]:
    """List workspaces available in the cloud by querying the metadata database."""
    try:
        # Read env file directly
        import os
        env_path = Path.cwd() / ".env.paperhub.local"
        if not env_path.exists():
            return _json_response({
                "schema_version": 1,
                "workspaces": [],
                "message": "No cloud configuration found",
            })

        env = {}
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip()

        # Check if cloud mode is enabled
        if env.get("PAPERHUB_SYNC_BACKEND_MODE") != "real":
            return _json_response({
                "schema_version": 1,
                "workspaces": [],
                "message": "Cloud sync not configured",
            })

        # Connect to PostgreSQL and query for workspace artifacts
        import psycopg

        dsn = f"host={env['PAPERHUB_PG_HOST']} port={env['PAPERHUB_PG_PORT']} dbname={env['PAPERHUB_PG_DB']} user={env['PAPERHUB_PG_USER']} password={env['PAPERHUB_PG_PASSWORD']}"
        with psycopg.connect(dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT DISTINCT artifact_id, payload FROM paperhub_sync_artifacts WHERE artifact_type = 'workspace' ORDER BY artifact_id"
                )
                rows = cur.fetchall()

        workspaces = []
        for row in rows:
            import json
            payload = json.loads(row[1]) if isinstance(row[1], str) else row[1]
            workspaces.append({
                "name": row[0],
                "created_at": payload.get("created_at", "") if payload else "",
            })

        return _json_response({
            "schema_version": 1,
            "workspaces": workspaces,
        })
    except Exception as exc:
        return _error(f"Failed to list workspaces: {exc}", 500)


def workspace_create(workspace_root: Path, body: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Create a new workspace."""
    name = body.get("name", "").strip()
    if not name:
        return _error("Workspace name is required", 400)
    if not name.replace("-", "").replace("_", "").isalnum():
        return _error("Workspace name must be alphanumeric (dashes and underscores allowed)", 400)

    try:
        ws = Workspace(workspace_root)
        ws.init(name)
        # Push to cloud if backends are configured
        try:
            ws.push_sync()
        except Exception:
            pass  # Cloud push is optional for local-only setup
        return _json_response({
            "schema_version": 1,
            "success": True,
            "workspace_name": name,
            "workspace_root": str(workspace_root),
        })
    except Exception as exc:
        return _error(f"Failed to create workspace: {exc}", 500)


def workspace_join(workspace_root: Path, body: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Join an existing workspace from the cloud."""
    name = body.get("name", "").strip()
    if not name:
        return _error("Workspace name is required", 400)

    try:
        ws = Workspace(workspace_root)
        # Initialize workspace locally first
        ws.init(name)
        # Pull from cloud
        ws.pull_sync()
        return _json_response({
            "schema_version": 1,
            "success": True,
            "workspace_name": name,
            "workspace_root": str(workspace_root),
        })
    except Exception as exc:
        return _error(f"Failed to join workspace: {exc}", 500)


def workspace_write_env(workspace_root: Path, body: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Write cloud configuration to .env.paperhub.local."""
    pg_dsn = body.get("pg_dsn", "").strip()
    oss_endpoint = body.get("oss_endpoint", "").strip()
    oss_bucket = body.get("oss_bucket", "").strip()
    oss_key = body.get("oss_key", "").strip()
    oss_secret = body.get("oss_secret", "").strip()

    if not all([pg_dsn, oss_endpoint, oss_bucket, oss_key, oss_secret]):
        return _error("All cloud configuration fields are required", 400)

    try:
        # Parse the DSN to extract individual components
        # DSN format: postgresql://user:pass@host:port/dbname
        import re
        match = re.match(r'postgresql://([^:@]+):([^@]+)@([^:]+):(\d+)/(.+)', pg_dsn)
        if match:
            pg_user, pg_password, pg_host, pg_port, pg_db = match.groups()
        else:
            return _error("Invalid PostgreSQL DSN format. Expected: postgresql://user:pass@host:port/dbname", 400)

        env_path = workspace_root / ".env.paperhub.local"
        env_content = f"""# PaperHub Cloud Configuration
PAPERHUB_SYNC_BACKEND_MODE=real
PAPERHUB_PG_HOST={pg_host}
PAPERHUB_PG_PORT={pg_port}
PAPERHUB_PG_DB={pg_db}
PAPERHUB_PG_USER={pg_user}
PAPERHUB_PG_PASSWORD={pg_password}
OSS_ENDPOINT={oss_endpoint}
OSS_BUCKET={oss_bucket}
OSS_ACCESS_KEY_ID={oss_key}
OSS_ACCESS_KEY_SECRET={oss_secret}
OSS_REGION=cn-beijing
"""
        env_path.write_text(env_content, encoding="utf-8")
        return _json_response({
            "schema_version": 1,
            "success": True,
            "message": "Configuration saved",
        })
    except Exception as exc:
        return _error(f"Failed to write configuration: {exc}", 500)
