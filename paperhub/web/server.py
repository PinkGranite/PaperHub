"""HTTP server for PaperHub HUD."""
from __future__ import annotations

import http.server
import socketserver
import json
import re
import sys
from pathlib import Path

from ..workspace import Workspace
from . import routes


class HUDRequestHandler(http.server.BaseHTTPRequestHandler):
    """Custom request handler with routing."""

    workspace: Workspace
    static_dir: Path

    def do_GET(self) -> None:
        import sys
        print(f"[DEBUG] do_GET: path={self.path}", file=sys.stderr)
        if self.path.startswith("/static/"):
            return self.serve_static()
        if self.path == "/" or self.path == "":
            self.path = "/static/hud.html"
            return self.serve_static()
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

        if method == "GET" and re.match(r"^/api/papers$", path):
            return routes.list_papers(ws)
        m = re.match(r"^/api/papers/([^/]+)$", path)
        if method == "GET" and m:
            return routes.get_paper(ws, m.group(1))
        m_get = re.match(r"^/api/papers/([^/]+)/notes/(.+)$", path)
        if method == "GET" and m_get:
            return routes.get_note(ws, m_get.group(1), m_get.group(2))
        m_put = re.match(r"^/api/papers/([^/]+)/notes/(.+)$", path)
        if method == "PUT" and m_put:
            body = self._read_body()
            return routes.put_note(ws, m_put.group(1), m_put.group(2), body)
        m = re.match(r"^/api/papers/([^/]+)/tags$", path)
        if method == "GET" and m:
            return routes.get_tags(ws, m.group(1))
        if method == "POST" and m:
            body = self._read_json()
            return routes.add_tag(ws, m.group(1), body.get("tag", ""))
        m_del = re.match(r"^/api/papers/([^/]+)/tags/(.+)$", path)
        if method == "DELETE" and m_del:
            return routes.remove_tag(ws, m_del.group(1), m_del.group(2))
        if method == "GET" and re.match(r"^/api/projects$", path):
            return routes.list_projects(ws)
        m_proj = re.match(r"^/api/projects/([^/]+)/papers$", path)
        if method == "GET" and m_proj:
            return routes.get_project_papers(ws, m_proj.group(1))
        # Project notes: list all notes
        m_notes = re.match(r"^/api/projects/([^/]+)/notes$", path)
        if method == "GET" and m_notes:
            return routes.get_project_notes(ws, m_notes.group(1))
        if method not in ("GET", "PUT", "DELETE") and m_notes:
            return {"error": "Method not allowed"}, 405
        # Project notes: get/put/delete individual note
        m_note = re.match(r"^/api/projects/([^/]+)/notes/(.+)$", path)
        if method == "GET" and m_note:
            return routes.get_project_note(ws, m_note.group(1), m_note.group(2))
        if method == "PUT" and m_note:
            body = self._read_body()
            return routes.put_project_note(ws, m_note.group(1), m_note.group(2), body)
        if method == "DELETE" and m_note:
            return routes.delete_project_note(ws, m_note.group(1), m_note.group(2))
        if method == "GET" and re.match(r"^/api/workspace/info$", path):
            return routes.workspace_info(ws)
        m_bib = re.match(r"^/api/extract/bib(?:/([^/]+))?$", path)
        if method == "GET" and m_bib:
            project = m_bib.group(1) if m_bib.group(1) else None
            return routes.extract_bibtex(ws, project=project)
        m_pdf = re.match(r"^/api/pdf/([^/]+)/(.+)$", path)
        if method == "GET" and m_pdf:
            return routes.serve_pdf(ws, m_pdf.group(1), m_pdf.group(2))
        return {"error": "Not found"}, 404

    def serve_static(self) -> None:
        import sys
        rel_path = self.path[len("/static/"):]
        print(f"[DEBUG] serve_static: path={self.path}, rel_path={rel_path}, static_dir={self.static_dir}", file=sys.stderr)
        if rel_path == "hud" or rel_path == "hud.html":
            rel_path = "hud.html"
        file_path = (self.static_dir / rel_path).resolve()
        print(f"[DEBUG] file_path={file_path}, exists={file_path.exists()}", file=sys.stderr)
        if not str(file_path).startswith(str(self.static_dir.resolve())):
            self.send_error(403, "Forbidden")
            return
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
        print(f"[HUD] {args[0]}", file=sys.stderr)


def run_server(ws: Workspace, *, host: str = "127.0.0.1", port: int = 8765) -> None:
    static_dir = Path(__file__).parent / "static"

    class Handler(HUDRequestHandler):
        pass

    Handler.workspace = ws
    Handler.static_dir = static_dir

    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer((host, port), Handler) as httpd:
        print(f"PaperHub HUD running at http://{host}:{port}/", file=sys.stderr)
        print(f"Workspace: {ws.root}", file=sys.stderr)
        httpd.serve_forever()
