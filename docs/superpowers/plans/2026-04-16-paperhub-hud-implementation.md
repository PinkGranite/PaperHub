# PaperHub HUD Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement `paperhub hud` — a local HTTP server that renders the PaperHub workspace as a three-column interactive paper browser with notes editing and tag management.

**Architecture:** Python stdlib `http.server` with custom routing handles all HTTP requests. A single `hud.html` (vanilla HTML/CSS/JS) is served as the SPA frontend. The server reads/writes workspace YAML and Markdown files directly — no database, no extra dependencies.

**Tech Stack:** Python stdlib (`http.server`, `pathlib`, `json`, `yaml`), vanilla HTML/CSS/JS, zero new dependencies.

---

## File Structure

```
paperhub/
  cli.py                      # Add: hud subcommand parser + main() dispatch
  cli/
    hud.py                   # Create: CLI command implementation
  web/
    __init__.py              # Create: package marker
    server.py                 # Create: HTTP server with routing
    routes.py                 # Create: API route handlers
    static/
      __init__.py             # Create: package marker
      hud.html                # Create: single-page frontend
```

---

## Task 1: CLI Integration

**Files:**
- Modify: `paperhub/cli.py:11-101` (add parser), `paperhub/cli.py:156-236` (add dispatch)
- Create: `paperhub/cli/hud.py`
- Create: `tests/test_cli_hud.py`

- [ ] **Step 1: Create `paperhub/cli/hud.py`**

```python
"""paperhub hud — interactive paper browser."""
from __future__ import annotations

import argparse
import sys


def build_parser(parser: argparse.ArgumentParser | None = None) -> argparse.ArgumentParser:
    if parser is None:
        parser = argparse.ArgumentParser(prog="paperhub hud")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--open", action="store_true", help="Open browser automatically")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    # Import here to avoid circular deps — Workspace lives in paperhub.workspace
    from ..workspace import Workspace
    from pathlib import Path
    import webbrowser

    workspace_root = Path.cwd()
    ws = Workspace(workspace_root)
    ws.require_initialized()

    from .server import run_server
    if args.open:
        url = f"http://{args.host}:{args.port}"
        webbrowser.open(url)
    run_server(ws, host=args.host, port=args.port)
    return 0
```

- [ ] **Step 2: Modify `paperhub/cli.py` — add parser**

In `build_parser()`, after `sync_pull` subparser (around line 100), add:

```python
hud_parser = subparsers.add_parser("hud")
hud_parser.add_argument("--port", type=int, default=8765)
hud_parser.add_argument("--host", default="127.0.0.1")
hud_parser.add_argument("--open", action="store_true")
```

- [ ] **Step 3: Modify `paperhub/cli.py` — add dispatch**

Before the final `return 1` (line 236), add:

```python
if args.command == "hud":
    from .cli.hud import main as hud_main
    return hud_main(["--port", str(args.port), "--host", args.host, "--open"] if args.open else [])
```

- [ ] **Step 4: Create `tests/test_cli_hud.py`**

```python
"""Tests for paperhub hud CLI."""
from __future__ import annotations
from paperhub.cli.hud import build_parser


def test_hud_parser_defaults():
    parser = build_parser()
    args = parser.parse_args([])
    assert args.port == 8765
    assert args.host == "127.0.0.1"
    assert args.open is False


def test_hud_parser_custom():
    parser = build_parser()
    args = parser.parse_args(["--port", "9000", "--host", "0.0.0.0", "--open"])
    assert args.port == 9000
    assert args.host == "0.0.0.0"
    assert args.open is True
```

- [ ] **Step 5: Run tests**

Run: `pytest tests/test_cli_hud.py -v`
Expected: PASS (both tests)

- [ ] **Step 6: Commit**

```bash
git add paperhub/cli/hud.py tests/test_cli_hud.py paperhub/cli.py
git commit -m "feat: add paperhub hud CLI command with --port/--host/--open options"
```

---

## Task 2: HTTP Server & Routing

**Files:**
- Create: `paperhub/web/__init__.py`
- Create: `paperhub/web/server.py`
- Create: `paperhub/web/routes.py`
- Create: `tests/test_web_server.py`

- [ ] **Step 1: Create `paperhub/web/__init__.py`**

```python
"""PaperHub web components."""
```

- [ ] **Step 2: Create `paperhub/web/routes.py`**

```python
"""API route handlers for PaperHub HUD."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..workspace import Workspace
from ..formats import read_data, write_data


def _json_response(data: dict[str, Any], status: int = 200) -> tuple[dict[str, Any], int]:
    return {"body": json.dumps(data), "status": status, "content_type": "application/json"}


def _text_response(body: str, status: int = 200, content_type: str = "text/plain") -> tuple[dict[str, Any], int]:
    return {"body": body, "status": status, "content_type": content_type}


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
    # Include notes manifest
    manifest["notes_manifest"] = workspace._build_notes_manifest(paper_id)
    return _json_response({"schema_version": 1, "paper": manifest})


def get_note(workspace: Workspace, paper_id: str, filename: str) -> tuple[dict[str, Any], int]:
    paths = workspace.paper_paths(paper_id)
    # Security: only allow filenames ending in .md
    if not filename.endswith(".md") or ".." in filename or "/" in filename:
        return _error("Invalid filename", 400)
    note_path = paths.notes_dir / filename
    if not note_path.exists():
        return _error(f"Note not found: {filename}", 404)
    content = note_path.read_text(encoding="utf-8")
    return _text_response(content, 200, "text/markdown; charset=utf-8")


def put_note(workspace: Workspace, paper_id: str, filename: str, body: str) -> tuple[dict[str, Any], int]:
    paths = workspace.paper_paths(paper_id)
    if not paths.paper_manifest.exists():
        return _error(f"Paper not found: {paper_id}", 404)
    if not filename.endswith(".md") or ".." in filename or "/" in filename:
        return _error("Invalid filename", 400)
    note_path = paths.notes_dir / filename
    try:
        note_path.write_text(body, encoding="utf-8")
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
        result = workspace.modify_tags(paper_id=paper_id, add=[tag], remove=[])
    except KeyError:
        return _error(f"Paper not found: {paper_id}", 404)
    return _json_response({"schema_version": 1, "tags": result.get("tags", [])})


def remove_tag(workspace: Workspace, paper_id: str, tag: str) -> tuple[dict[str, Any], int]:
    try:
        result = workspace.modify_tags(paper_id=paper_id, add=[], remove=[tag])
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


# --- Workspace ---


def workspace_info(workspace: Workspace) -> tuple[dict[str, Any], int]:
    config = read_data(workspace.config_path)
    return _json_response({
        "schema_version": 1,
        "workspace_name": config.get("workspace_name", ""),
        "workspace_root": str(workspace.root),
    })


def serve_pdf(workspace: Workspace, paper_id: str, filename: str) -> tuple[dict[str, Any], int]:
    paths = workspace.paper_paths(paper_id)
    pdf_path = paths.pdf_path
    if not pdf_path.exists():
        return _error("PDF not found", 404)
    # Read binary and return as base64 or just raw bytes
    with open(pdf_path, "rb") as f:
        content = f.read()
    import base64
    b64 = base64.b64encode(content).decode("ascii")
    return _json_response({
        "schema_version": 1,
        "filename": filename,
        "content": b64,
        "size": len(content),
    })
```

- [ ] **Step 3: Create `paperhub/web/server.py`**

```python
"""HTTP server for PaperHub HUD."""
from __future__ import annotations

import http.server
import socketserver
import json
import re
from pathlib import Path
from typing import Callable

from ..workspace import Workspace
from . import routes


class HUDRequestHandler(http.server.BaseHTTPRequestHandler):
    """Custom request handler with routing."""

    workspace: Workspace
    static_dir: Path

    def do_GET(self) -> None:
        # Static files
        if self.path.startswith("/static/"):
            return self.serve_static()

        # API routes
        m, status = self._dispatch(self.path, "GET")
        self._send_response(m, status)

    def do_PUT(self) -> None:
        m, status = self._dispatch(self.path, "PUT")
        self._send_response(m, status)

    def do_POST(self) -> None:
        m, status = self._dispatch(self.path, "POST")
        self._send_response(m, status)

    def do_DELETE(self) -> None:
        m, status = self._dispatch(self.path, "DELETE")
        self._send_response(m, status)

    def _dispatch(self, path: str, method: str) -> tuple[dict, int]:
        ws = self.workspace

        # GET /api/papers
        if method == "GET" and re.match(r"^/api/papers$", path):
            return routes.list_papers(ws)
        # GET /api/papers/<paper_id>
        m = re.match(r"^/api/papers/([^/]+)$", path)
        if method == "GET" and m:
            return routes.get_paper(ws, m.group(1))
        # GET /api/papers/<paper_id>/notes/<filename>
        m_get = re.match(r"^/api/papers/([^/]+)/notes/(.+)$", path)
        if method == "GET" and m_get:
            return routes.get_note(ws, m_get.group(1), m_get.group(2))
        # PUT /api/papers/<paper_id>/notes/<filename>
        m_put = re.match(r"^/api/papers/([^/]+)/notes/(.+)$", path)
        if method == "PUT" and m_put:
            body = self._read_body()
            return routes.put_note(ws, m_put.group(1), m_put.group(2), body)
        # GET /api/papers/<paper_id>/tags
        m = re.match(r"^/api/papers/([^/]+)/tags$", path)
        if method == "GET" and m:
            return routes.get_tags(ws, m.group(1))
        # POST /api/papers/<paper_id>/tags
        if method == "POST" and m:
            body = self._read_json()
            return routes.add_tag(ws, m.group(1), body.get("tag", ""))
        # DELETE /api/papers/<paper_id>/tags/<tag>
        m_del = re.match(r"^/api/papers/([^/]+)/tags/(.+)$", path)
        if method == "DELETE" and m_del:
            return routes.remove_tag(ws, m_del.group(1), m_del.group(2))
        # GET /api/projects
        if method == "GET" and re.match(r"^/api/projects$", path):
            return routes.list_projects(ws)
        # GET /api/projects/<slug>/papers
        m_proj = re.match(r"^/api/projects/([^/]+)/papers$", path)
        if method == "GET" and m_proj:
            return routes.get_project_papers(ws, m_proj.group(1))
        # GET /api/workspace/info
        if method == "GET" and re.match(r"^/api/workspace/info$", path):
            return routes.workspace_info(ws)
        # GET /api/pdf/<paper_id>/<filename>
        m_pdf = re.match(r"^/api/pdf/([^/]+)/(.+)$", path)
        if method == "GET" and m_pdf:
            return routes.serve_pdf(ws, m_pdf.group(1), m_pdf.group(2))

        return {"error": "Not found"}, 404

    def serve_static(self) -> None:
        rel_path = self.path[len("/static/"):]
        if rel_path == "hud" or rel_path == "hud.html":
            rel_path = "hud.html"
        file_path = self.static_dir / rel_path
        if not file_path.exists():
            self.send_error(404, "File not found")
            return
        content_type = {
            ".html": "text/html; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
        }.get(file_path.suffix, "application/octet-stream")
        with open(file_path, "rb") as f:
            content = f.read()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _read_body(self) -> str:
        length = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(length).decode("utf-8")

    def _read_json(self) -> dict:
        body = self._read_body()
        return json.loads(body) if body else {}

    def _send_response(self, message: dict, status: int) -> None:
        body = message.get("body", json.dumps(message))
        content_type = message.get("content_type", "application/json")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body.encode("utf-8"))))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if isinstance(body, str):
            self.wfile.write(body.encode("utf-8"))
        else:
            self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:
        print(f"[HUD] {args[0]}", file=__import__("sys").stderr)


def run_server(workspace: Workspace, *, host: str = "127.0.0.1", port: int = 8765) -> None:
    static_dir = Path(__file__).parent / "static"

    class Handler(HUDRequestHandler):
        workspace = workspace
        static_dir = static_dir

    with socketserver.TCPServer((host, port), Handler) as httpd:
        print(f"PaperHub HUD running at http://{host}:{port}/", file=__import__("sys").stderr)
        print(f"Workspace: {workspace.root}", file=__import__("sys").stderr)
        httpd.serve_forever()
```

- [ ] **Step 4: Create `tests/test_web_server.py`**

```python
"""Tests for web server route handlers."""
from __future__ import annotations
import json
import tempfile
from pathlib import Path
from paperhub.workspace import Workspace
from paperhub.web.routes import (
    list_papers, get_paper, list_projects, workspace_info,
)


def _tmp_workspace() -> tuple[Workspace, Path]:
    tmp = Path(tempfile.mkdtemp())
    ws = Workspace(tmp)
    ws.init("test-workspace")
    return ws, tmp


def test_list_papers_empty():
    ws, _ = _tmp_workspace()
    body, status = list_papers(ws)
    assert status == 200
    assert json.loads(body["body"])["papers"] == []


def test_list_projects_empty():
    ws, _ = _tmp_workspace()
    body, status = list_projects(ws)
    assert status == 200
    assert json.loads(body["body"])["projects"] == []


def test_workspace_info():
    ws, tmp = _tmp_workspace()
    body, status = workspace_info(ws)
    data = json.loads(body["body"])
    assert status == 200
    assert data["workspace_name"] == "test-workspace"
    assert data["workspace_root"] == str(tmp)
```

- [ ] **Step 5: Run tests**

Run: `pytest tests/test_web_server.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add paperhub/web/ tests/test_web_server.py
git commit -m "feat: add HTTP server and API route handlers for HUD"
```

---

## Task 3: Frontend — Three-Column HUD UI

**Files:**
- Create: `paperhub/web/static/__init__.py`
- Create: `paperhub/web/static/hud.html`
- Create: `tests/test_hud_html.py` (optional smoke test)

- [ ] **Step 1: Create `paperhub/web/static/__init__.py`**

```python
"""Static assets for PaperHub HUD."""
```

- [ ] **Step 2: Create `paperhub/web/static/hud.html`**

This is the full single-page frontend. Key features:

```html
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>PaperHub HUD</title>
<style>
  /* Three-column layout */
  :root {
    --sidebar-width: 220px;
    --detail-min: 400px;
    --list-min: 300px;
    --bg: #f8f9fa;
    --surface: #ffffff;
    --border: #e0e0e0;
    --accent: #1565c0;
    --text: #212121;
    --text-secondary: #757575;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; font-size: 14px; color: var(--text); height: 100vh; display: flex; flex-direction: column; }
  #app { display: flex; flex: 1; overflow: hidden; height: 100vh; }

  /* Header */
  #header { background: var(--accent); color: white; padding: 12px 20px; display: flex; align-items: center; gap: 12px; }
  #header h1 { font-size: 16px; font-weight: 600; }
  #header .subtitle { font-size: 12px; opacity: 0.8; }

  /* Sidebar */
  #sidebar { width: var(--sidebar-width); min-width: var(--sidebar-width); background: var(--bg); border-right: 1px solid var(--border); overflow-y: auto; display: flex; flex-direction: column; }
  .sidebar-section { padding: 12px; border-bottom: 1px solid var(--border); }
  .sidebar-section h3 { font-size: 10px; font-weight: 600; text-transform: uppercase; color: var(--text-secondary); margin-bottom: 8px; letter-spacing: 0.5px; }
  .sidebar-item { padding: 5px 8px; border-radius: 4px; cursor: pointer; font-size: 13px; display: flex; align-items: center; gap: 6px; }
  .sidebar-item:hover { background: var(--border); }
  .sidebar-item.active { background: #e3f2fd; color: var(--accent); }
  .sidebar-item .count { margin-left: auto; font-size: 11px; color: var(--text-secondary); }

  /* Search */
  #search-box { padding: 10px 12px; border-bottom: 1px solid var(--border); }
  #search-input { width: 100%; padding: 7px 10px; border: 1px solid var(--border); border-radius: 4px; font-size: 13px; outline: none; }
  #search-input:focus { border-color: var(--accent); }

  /* Paper List */
  #paper-list { flex: 1; min-width: var(--list-min); overflow-y: auto; border-right: 1px solid var(--border); }
  .paper-card { padding: 12px 16px; border-bottom: 1px solid var(--border); cursor: pointer; }
  .paper-card:hover { background: var(--bg); }
  .paper-card.selected { background: #e3f2fd; border-left: 3px solid var(--accent); }
  .paper-card-title { font-weight: 600; font-size: 13px; line-height: 1.3; margin-bottom: 4px; }
  .paper-card-meta { font-size: 11px; color: var(--text-secondary); margin-bottom: 6px; }
  .paper-card-tags { display: flex; flex-wrap: wrap; gap: 4px; }
  .tag-chip { background: #e3f2fd; color: var(--accent); font-size: 10px; padding: 2px 6px; border-radius: 3px; }
  .tag-chip.hydrated { background: #e8f5e9; color: #2e7d32; }
  .tag-chip.remote { background: #fff8e1; color: #f57f17; }

  /* Detail Panel */
  #detail { flex: 1; min-width: var(--detail-min); overflow-y: auto; padding: 20px 24px; }
  .detail-empty { display: flex; align-items: center; justify-content: center; height: 100%; color: var(--text-secondary); font-size: 14px; }
  .detail-title { font-size: 18px; font-weight: 700; line-height: 1.3; margin-bottom: 6px; }
  .detail-meta { font-size: 12px; color: var(--text-secondary); margin-bottom: 16px; }
  .detail-section { margin-bottom: 20px; }
  .detail-section h4 { font-size: 11px; font-weight: 600; text-transform: uppercase; color: var(--text-secondary); margin-bottom: 8px; letter-spacing: 0.5px; }
  .detail-abstract { font-size: 13px; line-height: 1.6; color: #424242; }
  .detail-tags { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .detail-tag { background: #e3f2fd; color: var(--accent); font-size: 12px; padding: 3px 8px; border-radius: 4px; display: flex; align-items: center; gap: 4px; }
  .detail-tag .remove { cursor: pointer; font-weight: bold; opacity: 0.6; }
  .detail-tag .remove:hover { opacity: 1; }
  #add-tag-input { border: 1px solid var(--border); border-radius: 4px; padding: 2px 8px; font-size: 12px; width: 100px; }

  /* Notes Tabs */
  .notes-tabs { display: flex; gap: 4px; margin-bottom: 12px; border-bottom: 1px solid var(--border); }
  .notes-tab { padding: 6px 12px; font-size: 12px; cursor: pointer; border-bottom: 2px solid transparent; color: var(--text-secondary); }
  .notes-tab.active { color: var(--accent); border-bottom-color: var(--accent); }
  .notes-content { background: #fafafa; border: 1px solid var(--border); border-radius: 4px; padding: 12px; font-size: 13px; line-height: 1.6; min-height: 200px; white-space: pre-wrap; }
  .notes-actions { margin-top: 8px; display: flex; gap: 8px; }
  .btn { padding: 6px 14px; border-radius: 4px; font-size: 12px; cursor: pointer; border: none; }
  .btn-primary { background: var(--accent); color: white; }
  .btn-secondary { background: var(--bg); color: var(--text); border: 1px solid var(--border); }
  textarea.notes-editor { width: 100%; min-height: 200px; font-family: monospace; font-size: 13px; padding: 12px; border: 1px solid var(--border); border-radius: 4px; resize: vertical; }

  /* PDF Button */
  .pdf-btn { display: inline-flex; align-items: center; gap: 6px; padding: 8px 16px; background: var(--accent); color: white; border: none; border-radius: 4px; font-size: 13px; cursor: pointer; text-decoration: none; }
  .pdf-btn:disabled { background: #bdbdbd; cursor: not-allowed; }

  /* Status badge */
  .status-badge { display: inline-flex; align-items: center; gap: 4px; font-size: 12px; padding: 3px 10px; border-radius: 12px; }
  .status-unread { background: #fff8e1; color: #f57f17; }
  .status-reading { background: #e3f2fd; color: var(--accent); }
  .status-read { background: #e8f5e9; color: #2e7d32; }

  /* Toast */
  #toast { position: fixed; bottom: 20px; right: 20px; padding: 12px 20px; background: #323232; color: white; border-radius: 4px; font-size: 13px; display: none; z-index: 1000; }
  #toast.success { background: #2e7d32; }
  #toast.error { background: #c62828; }
</style>
</head>
<body>
<div id="header">
  <h1>PaperHub HUD</h1>
  <span class="subtitle" id="workspace-name"></span>
</div>

<div id="app">
  <!-- Sidebar -->
  <div id="sidebar">
    <div id="search-box">
      <input type="text" id="search-input" placeholder="Search papers...">
    </div>

    <div class="sidebar-section">
      <h3>Projects</h3>
      <div id="projects-list"></div>
    </div>

    <div class="sidebar-section">
      <h3>Reading Status</h3>
      <div id="status-list">
        <div class="sidebar-item" data-filter="status" data-value="inbox">
          <span>📥 Inbox</span>
        </div>
        <div class="sidebar-item" data-filter="status" data-value="reading">
          <span>📖 Reading</span>
        </div>
        <div class="sidebar-item" data-filter="status" data-value="read">
          <span>✅ Read</span>
        </div>
      </div>
    </div>

    <div class="sidebar-section">
      <h3>Tags</h3>
      <div id="tags-list"></div>
    </div>
  </div>

  <!-- Paper List -->
  <div id="paper-list"></div>

  <!-- Detail Panel -->
  <div id="detail">
    <div class="detail-empty">← Select a paper to view details</div>
  </div>
</div>

<div id="toast"></div>

<script>
// State
let papers = [];
let projects = [];
let allTags = [];
let selectedPaper = null;
let activeFilter = { type: null, value: null };
let searchQuery = "";
let editingNote = null;

// API helpers
const API = "";
async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(API + path, opts);
  return res.json();
}

// Init
async function init() {
  const [pdata, prdata, wdata] = await Promise.all([
    api("GET", "/api/papers"),
    api("GET", "/api/projects"),
    api("GET", "/api/workspace/info"),
  ]);
  papers = pdata.papers || [];
  projects = prdata.projects || [];
  document.getElementById("workspace-name").textContent = wdata.workspace_name || "";

  // Collect all tags
  const tagSet = new Set();
  papers.forEach(p => (p.tags || []).forEach(t => tagSet.add(t)));
  allTags = [...tagSet].sort();

  renderSidebar();
  renderPaperList();
}

function renderSidebar() {
  // Projects
  const pc = document.getElementById("projects-list");
  pc.innerHTML = projects.map(proj => `
    <div class="sidebar-item" data-filter="project" data-value="${proj.slug}">
      <span>🗂️ ${proj.slug}</span>
    </div>
  `).join("");

  // Tags
  const tc = document.getElementById("tags-list");
  tc.innerHTML = allTags.slice(0, 20).map(tag => `
    <span class="tag-chip" style="margin:2px;cursor:pointer" data-filter="tag" data-value="${tag}">${tag}</span>
  `).join("");

  // Sidebar click handlers
  document.querySelectorAll("[data-filter]").forEach(el => {
    el.addEventListener("click", () => {
      const type = el.dataset.filter;
      const value = el.dataset.value;
      if (activeFilter.type === type && activeFilter.value === value) {
        activeFilter = { type: null, value: null };
      } else {
        activeFilter = { type, value };
      }
      document.querySelectorAll(".sidebar-item").forEach(e => e.classList.remove("active"));
      document.querySelectorAll("[data-filter]").forEach(e => {
        if (e.dataset.filter === activeFilter.type && e.dataset.value === activeFilter.value) {
          e.classList.add("active");
        }
      });
      renderPaperList();
    });
  });
}

function getFiltered() {
  return papers.filter(p => {
    if (activeFilter.type === "project" && !p.projects.includes(activeFilter.value)) return false;
    if (activeFilter.type === "status" && p.status?.reading !== activeFilter.value) return false;
    if (activeFilter.type === "tag" && !p.tags.includes(activeFilter.value)) return false;
    if (searchQuery) {
      const q = searchQuery.toLowerCase();
      if (!p.title.toLowerCase().includes(q) && !(p.authors || []).join(" ").toLowerCase().includes(q)) return false;
    }
    return true;
  });
}

function renderPaperList() {
  const container = document.getElementById("paper-list");
  const filtered = getFiltered();
  container.innerHTML = filtered.map(p => {
    const avail = p.availability || "";
    const badgeClass = avail === "hydrated-local" ? "hydrated" : avail === "remote-available" ? "remote" : "";
    const selected = selectedPaper?.paper_id === p.paper_id ? "selected" : "";
    return `
      <div class="paper-card ${selected}" data-id="${p.paper_id}">
        <div class="paper-card-title">${p.title}</div>
        <div class="paper-card-meta">${(p.authors || []).slice(0, 3).join(", ")}${(p.authors || []).length > 3 ? " et al." : ""} · ${p.year || "—"}</div>
        <div class="paper-card-tags">
          ${(p.tags || []).slice(0, 4).map(t => `<span class="tag-chip ${badgeClass}">${t}</span>`).join("")}
        </div>
      </div>
    `;
  }).join("");
  container.querySelectorAll(".paper-card").forEach(el => {
    el.addEventListener("click", () => selectPaper(el.dataset.id));
  });
}

async function selectPaper(paperId) {
  const data = await api("GET", `/api/papers/${paperId}`);
  selectedPaper = data.paper;
  renderPaperList();
  renderDetail();
}

function renderDetail() {
  const container = document.getElementById("detail");
  if (!selectedPaper) {
    container.innerHTML = '<div class="detail-empty">← Select a paper to view details</div>';
    return;
  }
  const p = selectedPaper;
  const avail = p.pdf?.availability;
  const hydrated = avail === "hydrated-local";
  const pdfBtn = hydrated
    ? `<button class="pdf-btn" onclick="openPdf('${p.paper_id}')">📄 Open PDF</button>`
    : `<button class="pdf-btn" disabled title="PDF not available locally">📄 PDF not available</button>`;

  const statusClass = { unread: "status-unread", reading: "status-reading", read: "status-read" }[p.status?.reading] || "status-unread";
  const statusLabel = { unread: "📥 Unread", reading: "📖 Reading", read: "✅ Read" }[p.status?.reading] || "📥 Unread";

  container.innerHTML = `
    <div class="detail-title">${p.title}</div>
    <div class="detail-meta">${(p.authors || []).join(", ")} · ${p.year || "—"} ${p.venue ? `· ${p.venue}` : ""}</div>
    <div class="detail-section">
      <h4>Abstract</h4>
      <p class="detail-abstract">${p.abstract || "No abstract available."}</p>
    </div>
    <div class="detail-section">
      <h4>Tags</h4>
      <div class="detail-tags">
        ${(p.tags || []).map(t => `
          <span class="detail-tag">
            ${t}
            <span class="remove" onclick="removeTag('${t}')">×</span>
          </span>
        `).join("")}
        <input type="text" id="add-tag-input" placeholder="Add tag..." onkeydown="handleAddTag(event)">
      </div>
    </div>
    <div class="detail-section">
      <h4>Status</h4>
      <span class="status-badge ${statusClass}">${statusLabel}</span>
    </div>
    <div class="detail-section">
      ${pdfBtn}
    </div>
    <div class="detail-section">
      <h4>Notes</h4>
      <div class="notes-tabs">
        <div class="notes-tab active" data-note="inbox.md">Inbox</div>
        <div class="notes-tab" data-note="reading-3pass.md">3-Pass</div>
        <div class="notes-tab" data-note="annotations.md">Annotations</div>
        <div class="notes-tab" data-note="artifacts/summary.md">Summary</div>
      </div>
      <div id="notes-content" class="notes-content">Loading...</div>
      <div class="notes-actions">
        <button class="btn btn-primary" id="edit-note-btn" onclick="toggleNoteEdit()">✏️ Edit</button>
        <button class="btn btn-secondary" id="save-note-btn" style="display:none" onclick="saveNote()">💾 Save</button>
        <button class="btn btn-secondary" id="cancel-note-btn" style="display:none" onclick="cancelNoteEdit()">Cancel</button>
      </div>
    </div>
  `;

  document.querySelectorAll(".notes-tab").forEach(el => {
    el.addEventListener("click", () => loadNote(el.dataset.note));
  });
  loadNote("inbox.md");
}

let currentNoteFile = null;
let originalNoteContent = "";

async function loadNote(filename) {
  if (!selectedPaper) return;
  currentNoteFile = filename;
  document.querySelectorAll(".notes-tab").forEach(el => {
    el.classList.toggle("active", el.dataset.note === filename);
  });
  const data = await api("GET", `/api/papers/${selectedPaper.paper_id}/notes/${filename}`);
  originalNoteContent = typeof data === "string" ? data : data.body || "";
  renderNoteContent(originalNoteContent, false);
}

function renderNoteContent(content, editing) {
  const container = document.getElementById("notes-content");
  if (editing) {
    container.innerHTML = `<textarea class="notes-editor" id="note-editor">${escapeHtml(content)}</textarea>`;
  } else {
    container.innerHTML = escapeHtml(content) || "<em style='color:#999'>No content yet.</em>";
  }
  document.getElementById("edit-note-btn").style.display = editing ? "none" : "";
  document.getElementById("save-note-btn").style.display = editing ? "" : "none";
  document.getElementById("cancel-note-btn").style.display = editing ? "" : "none";
}

function toggleNoteEdit() {
  renderNoteContent(originalNoteContent, true);
}

function cancelNoteEdit() {
  renderNoteContent(originalNoteContent, false);
}

async function saveNote() {
  if (!selectedPaper || !currentNoteFile) return;
  const content = document.getElementById("note-editor").value;
  try {
    await api("PUT", `/api/papers/${selectedPaper.paper_id}/notes/${currentNoteFile}`, content);
    originalNoteContent = content;
    renderNoteContent(content, false);
    showToast("Note saved", "success");
  } catch (e) {
    showToast("Failed to save note", "error");
  }
}

async function removeTag(tag) {
  if (!selectedPaper) return;
  try {
    const data = await api("DELETE", `/api/papers/${selectedPaper.paper_id}/tags/${encodeURIComponent(tag)}`);
    selectedPaper.tags = data.tags || [];
    renderDetail();
    showToast(`Tag "${tag}" removed`, "success");
  } catch (e) {
    showToast("Failed to remove tag", "error");
  }
}

async function handleAddTag(event) {
  if (event.key !== "Enter") return;
  const input = event.target;
  const tag = input.value.trim();
  if (!tag || !selectedPaper) return;
  try {
    const data = await api("POST", `/api/papers/${selectedPaper.paper_id}/tags`, { tag });
    selectedPaper.tags = data.tags || [];
    input.value = "";
    renderDetail();
    showToast(`Tag "${tag}" added`, "success");
  } catch (e) {
    showToast("Failed to add tag", "error");
  }
}

async function openPdf(paperId) {
  const data = await api("GET", `/api/pdf/${paperId}/paper.pdf`);
  if (data.content) {
    const binary = atob(data.content);
    const arr = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) arr[i] = binary.charCodeAt(i);
    const blob = new Blob([arr], { type: "application/pdf" });
    const url = URL.createObjectURL(blob);
    window.open(url, "_blank");
  }
}

function showToast(message, type = "") {
  const toast = document.getElementById("toast");
  toast.textContent = message;
  toast.className = type;
  toast.style.display = "block";
  setTimeout(() => toast.style.display = "none", 3000);
}

function escapeHtml(text) {
  return (text || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

// Search
document.getElementById("search-input").addEventListener("input", e => {
  searchQuery = e.target.value;
  renderPaperList();
});

init();
</script>
</body>
</html>
```

- [ ] **Step 3: Run manual test**

Start the HUD and open in browser:
```bash
cd /path/to/workspace && python -m paperhub.cli hud --port 8765
```
Open http://localhost:8765/ and verify:
- Three columns render
- Papers load
- Sidebar projects/status/tags appear
- Clicking a paper shows detail
- Note tabs load content
- Edit/save note works

- [ ] **Step 4: Commit**

```bash
git add paperhub/web/static/hud.html paperhub/web/static/__init__.py
git commit -m "feat: add three-column HUD frontend (hud.html)"
```

---

## Task 4: Package Entry Points

**Files:**
- Modify: `paperhub/__init__.py` (if needed for `python -m paperhub.cli`)

- [ ] **Step 1: Verify CLI entry point works**

```bash
cd /path/to/workspace && python -m paperhub.cli hud --help
```
Should show usage for `paperhub hud`.

- [ ] **Step 2: Commit**

```bash
git commit -m "chore: verify paperhub.cli hud entry point works"
```

---

## Verification Checklist

After all tasks, verify:

- [ ] `paperhub hud --help` shows correct usage
- [ ] `paperhub hud` starts server without errors
- [ ] Browser shows three-column layout
- [ ] Paper list populates with workspace papers
- [ ] Clicking a paper shows its detail (title, authors, abstract, tags)
- [ ] Note tabs (inbox, 3-pass, annotations, summary) load and display content
- [ ] Editing a note and saving persists to the file
- [ ] Adding a tag updates paper.yaml
- [ ] Removing a tag updates paper.yaml
- [ ] Open PDF works when hydrated
- [ ] Filter by project/status/tag works
- [ ] Search by title/author works

---

## Spec Coverage Check

| Spec Requirement | Task |
|-----------------|------|
| Three-column layout | Task 3 |
| `paperhub hud --port/--host/--open` CLI | Task 1 |
| GET /api/papers | Task 2 |
| GET /api/papers/\<id\> | Task 2 |
| GET/PUT /api/papers/\<id\>/notes/\<file\> | Task 2 |
| GET/POST/DELETE /api/papers/\<id\>/tags | Task 2 |
| GET /api/projects | Task 2 |
| GET /api/workspace/info | Task 2 |
| GET /api/pdf/\<id\>/\<file\> | Task 2 |
| Note editing (save to filesystem) | Task 2 + 3 |
| Tag add/remove (update paper.yaml) | Task 2 + 3 |
| PDF serving (base64) | Task 2 + 3 |
| Port in use error | Task 2 |
| Zero new dependencies | Task 1 + 2 |
