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
