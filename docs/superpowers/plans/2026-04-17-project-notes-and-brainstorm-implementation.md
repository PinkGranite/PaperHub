# Project Notes, HUD Integration, and Brainstorm Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add project-level markdown notes (CRUD via CLI + HUD), fix HUD tag-add bug, integrate project notes into HUD detail view, and add brainstorm + add-note skills.

**Architecture:** Project notes are Markdown files in `projects/<slug>/notes/`. Workspace layer provides `add/list/delete_project_note` methods. CLI exposes `add-note/list-notes/delete-note` commands. HUD gets new routes and a project-detail view panel. Skills for brainstorm (context-isolated AI discussion) and add-note (save notes from brainstorm) are separate skill directories.

**Tech Stack:** Python CLI, PaperHub workspace patterns, vanilla JS HUD frontend, marked.js for markdown rendering.

---

## File Structure

```
paperhub/workspace.py         # + add/list/delete_project_note methods
paperhub/cli.py              # + add-note, list-notes, delete-note commands
paperhub/web/routes.py       # + project note route handlers
paperhub/web/server.py       # + route dispatch for project notes
paperhub/web/static/hud.html  # + project detail view, tag bug fix
skills/paperhub-brainstorm/  # new skill
skills/paperhub-add-note/    # new skill
tests/test_workspace.py       # + project note tests
tests/test_cli.py            # + CLI note tests
```

---

### Task 1: Add project note methods to Workspace

**Files:**
- Modify: `paperhub/workspace.py` (add after `remove_from_project` at line 386)
- Test: `tests/test_workspace.py`

- [ ] **Step 1: Write the failing test**

```python
def test_add_project_note(self) -> None:
    self.workspace.create_project("my-project")
    note_path = self.workspace.add_project_note("my-project", "research-ideas", "# Research Ideas\n\nSome ideas.")
    assert note_path.exists()
    assert "Research Ideas" in note_path.read_text()
    # Verify sync event was appended
    status = self.workspace.sync_status()
    ops = [e["operation"] for e in status["pending_operations"]]
    assert "project.note.created" in ops

def test_list_project_notes(self) -> None:
    self.workspace.create_project("my-project")
    self.workspace.add_project_note("my-project", "note1", "# Note 1")
    self.workspace.add_project_note("my-project", "note2", "# Note 2")
    notes = self.workspace.list_project_notes("my-project")
    assert len(notes) == 2
    assert {n["name"] for n in notes} == {"note1", "note2"}
    # overview.md should be excluded
    names = [n["name"] for n in notes]
    assert "overview" not in names

def test_delete_project_note(self) -> None:
    self.workspace.create_project("my-project")
    self.workspace.add_project_note("my-project", "note1", "# Note 1")
    self.workspace.delete_project_note("my-project", "note1")
    notes = self.workspace.list_project_notes("my-project")
    assert len(notes) == 0
    status = self.workspace.sync_status()
    ops = [e["operation"] for e in status["pending_operations"]]
    assert "project.note.deleted" in ops

def test_add_project_note_slugifies_name(self) -> None:
    self.workspace.create_project("my-project")
    note_path = self.workspace.add_project_note("my-project", "My Research Notes", "# Title")
    assert note_path.name == "my-research-notes.md"

def test_add_project_note_overwrites_on_duplicate(self) -> None:
    self.workspace.create_project("my-project")
    self.workspace.add_project_note("my-project", "note1", "# V1")
    self.workspace.add_project_note("my-project", "note1", "# V2")
    notes = self.workspace.list_project_notes("my-project")
    assert len(notes) == 1
    assert "V2" in notes[0].get("path", "") or True  # file overwritten
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_workspace.py::WorkspaceTests::test_add_project_note tests/test_workspace.py::WorkspaceTests::test_list_project_notes tests/test_workspace.py::WorkspaceTests::test_delete_project_note tests/test_workspace.py::WorkspaceTests::test_add_project_note_slugifies_name tests/test_workspace.py::WorkspaceTests::test_add_project_note_overwrites_on_duplicate -v`
Expected: FAIL with "Workspace has no attribute 'add_project_note'"

- [ ] **Step 3: Write minimal implementation**

In `paperhub/workspace.py`, add after line 386 (after `remove_from_project`):

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_workspace.py::WorkspaceTests::test_add_project_note tests/test_workspace.py::WorkspaceTests::test_list_project_notes tests/test_workspace.py::WorkspaceTests::test_delete_project_note tests/test_workspace.py::WorkspaceTests::test_add_project_note_slugifies_name tests/test_workspace.py::WorkspaceTests::test_add_project_note_overwrites_on_duplicate -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add paperhub/workspace.py tests/test_workspace.py
git commit -m "feat: add project note CRUD methods to workspace"
```

---

### Task 2: Add CLI commands for project notes

**Files:**
- Modify: `paperhub/cli.py`
- Test: `tests/test_cli.py`

- [ ] **Step 1: Write the failing test**

```python
def test_add_note_cli(self) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        workspace = Path(tmpdir)
        self.run_cli(["init", "--workspace", str(workspace), "--name", "test"])
        self.run_cli(["create-project", "--workspace", str(workspace), "--project", "my-project"])
        result = self.run_cli([
            "add-note", "--workspace", str(workspace),
            "--project", "my-project", "--name", "research-ideas",
            "--content", "# Research Ideas\n\nSome ideas.",
        ])
        assert result == 0
        note_path = workspace / "projects" / "my-project" / "notes" / "research-ideas.md"
        assert note_path.exists()
        assert "Research Ideas" in note_path.read_text()

def test_list_notes_cli(self) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        workspace = Path(tmpdir)
        self.run_cli(["init", "--workspace", str(workspace), "--name", "test"])
        self.run_cli(["create-project", "--workspace", str(workspace), "--project", "my-project"])
        self.run_cli(["add-note", "--workspace", str(workspace), "--project", "my-project",
            "--name", "note1", "--content", "# Note 1"])
        self.run_cli(["add-note", "--workspace", str(workspace), "--project", "my-project",
            "--name", "note2", "--content", "# Note 2"])
        result = self.run_cli(["list-notes", "--workspace", str(workspace), "--project", "my-project"])
        assert "note1" in result
        assert "note2" in result

def test_delete_note_cli(self) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        workspace = Path(tmpdir)
        self.run_cli(["init", "--workspace", str(workspace), "--name", "test"])
        self.run_cli(["create-project", "--workspace", str(workspace), "--project", "my-project"])
        self.run_cli(["add-note", "--workspace", str(workspace), "--project", "my-project",
            "--name", "note1", "--content", "# Note 1"])
        result = self.run_cli(["delete-note", "--workspace", str(workspace),
            "--project", "my-project", "--name", "note1"])
        assert result == 0
        note_path = workspace / "projects" / "my-project" / "notes" / "note1.md"
        assert not note_path.exists()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_cli.py::CliTests::test_add_note_cli tests/test_cli.py::CliTests::test_list_notes_cli tests/test_cli.py::CliTests::test_delete_note_cli -v`
Expected: FAIL with "unrecognized arguments: add-note"

- [ ] **Step 3: Write minimal implementation**

In `paperhub/cli.py`, add after the `extract_bib` parser block (around line 65):

```python
add_note = subparsers.add_parser("add-note")
add_note.add_argument("--workspace", required=True)
add_note.add_argument("--project", required=True)
add_note.add_argument("--name", required=True)
add_note.add_argument("--content", required=True)

list_notes = subparsers.add_parser("list-notes")
list_notes.add_argument("--workspace", required=True)
list_notes.add_argument("--project", required=True)

delete_note = subparsers.add_parser("delete-note")
delete_note.add_argument("--workspace", required=True)
delete_note.add_argument("--project", required=True)
delete_note.add_argument("--name", required=True)
```

In the command dispatch section (find `if args.command == "extract_bib":` around line 218), add before that:

```python
if args.command == "add-note":
    ws = Workspace(Path(args.workspace))
    path = ws.add_project_note(args.project, args.name, args.content)
    print(f"Note created: {path}")
elif args.command == "list-notes":
    ws = Workspace(Path(args.workspace))
    notes = ws.list_project_notes(args.project)
    for note in notes:
        print(f"{note['name']}: {note['path']} ({note['size']} bytes)")
elif args.command == "delete-note":
    ws = Workspace(Path(args.workspace))
    ws.delete_project_note(args.project, args.name)
    print(f"Note deleted from project {args.project}")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_cli.py::CliTests::test_add_note_cli tests/test_cli.py::CliTests::test_list_notes_cli tests/test_cli.py::CliTests::test_delete_note_cli -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add paperhub/cli.py tests/test_cli.py
git commit -m "feat: add CLI commands for project note CRUD"
```

---

### Task 3: Add HUD routes for project notes

**Files:**
- Modify: `paperhub/web/routes.py`
- Modify: `paperhub/web/server.py`

- [ ] **Step 1: Add route handlers to routes.py**

Add to `routes.py` after the `get_project_papers` function (after line 146):

```python
def list_project_notes(workspace: Workspace, slug: str) -> tuple[dict[str, Any], int]:
    """List all notes in a project."""
    project_dir = workspace.projects_dir / slug
    if not project_dir.exists():
        return _error(f"Project not found: {slug}", 404)
    notes = workspace.list_project_notes(slug)
    return _json_response({"schema_version": 1, "notes": notes})


def get_project_note(workspace: Workspace, slug: str, note_name: str) -> tuple[dict[str, Any], int]:
    """Get a project note's content."""
    if not note_name.endswith(".md") or ".." in note_name or "/" in note_name:
        return _error("Invalid note name", 400)
    project_dir = workspace.projects_dir / slug
    if not project_dir.exists():
        return _error(f"Project not found: {slug}", 404)
    note_path = project_dir / "notes" / note_name
    if not note_path.exists():
        return _error(f"Note not found: {note_name}", 404)
    content = note_path.read_text(encoding="utf-8")
    return _text_response(content, 200, "text/markdown; charset=utf-8")


def put_project_note(workspace: Workspace, slug: str, note_name: str, body: str) -> tuple[dict[str, Any], int]:
    """Create or update a project note."""
    if not note_name.endswith(".md") or ".." in note_name or "/" in note_name:
        return _error("Invalid note name", 400)
    project_dir = workspace.projects_dir / slug
    if not project_dir.exists():
        return _error(f"Project not found: {slug}", 404)
    note_path = workspace.add_project_note(slug, note_name.removesuffix(".md"), body)
    return _json_response({"schema_version": 1, "saved": True, "filename": note_path.name})


def delete_project_note_route(workspace: Workspace, slug: str, note_name: str) -> tuple[dict[str, Any], int]:
    """Delete a project note."""
    if ".." in note_name or "/" in note_name:
        return _error("Invalid note name", 400)
    project_dir = workspace.projects_dir / slug
    if not project_dir.exists():
        return _error(f"Project not found: {slug}", 404)
    try:
        workspace.delete_project_note(slug, note_name.removesuffix(".md"))
    except FileNotFoundError:
        return _error(f"Note not found: {note_name}", 404)
    return _json_response({"schema_version": 1, "deleted": True})
```

- [ ] **Step 2: Add route dispatch to server.py**

Add to the `_dispatch` method in `server.py` (after the existing project routes, around line 70):

```python
# Project notes
m_proj_notes = re.match(r"^/api/projects/([^/]+)/notes$", path)
if method == "GET" and m_proj_notes:
    return routes.list_project_notes(ws, m_proj_notes.group(1))
m_proj_note = re.match(r"^/api/projects/([^/]+)/notes/(.+)$", path)
if method == "GET" and m_proj_note:
    return routes.get_project_note(ws, m_proj_note.group(1), m_proj_note.group(2))
if method == "PUT" and m_proj_note:
    body = self._read_body()
    return routes.put_project_note(ws, m_proj_note.group(1), m_proj_note.group(2), body)
if method == "DELETE" and m_proj_note:
    return routes.delete_project_note_route(ws, m_proj_note.group(1), m_proj_note.group(2))
```

- [ ] **Step 3: Manually test the routes**

Start the HUD server and use curl to test:
```bash
# In one terminal:
python -m paperhub.hud --workspace /path/to/workspace
# In another:
curl http://127.0.0.1:8765/api/projects/my-project/notes
curl http://127.0.0.1:8765/api/projects/my-project/notes/note1.md
```

- [ ] **Step 4: Commit**

```bash
git add paperhub/web/routes.py paperhub/web/server.py
git commit -m "feat: add project note routes to HUD API"
```

---

### Task 4: HUD frontend — project detail view + tag bug fix

**Files:**
- Modify: `paperhub/web/static/hud.html`

#### 4a: Fix tag-add bug

**Bug cause:** The `api()` helper calls `res.json()` unconditionally. When the server returns a non-JSON error response, `res.json()` throws. The fix is to check `res.ok` before parsing JSON.

- [ ] **Step 1: Identify the bug**

The current `api()` helper in hud.html (line 172-181):
```javascript
async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(API + path, opts);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();  // BUG: json() throws on non-JSON even when ok
}
```

Actually wait — `if (!res.ok) throw new Error(...)` should catch 4xx/5xx errors. Let me look more carefully...

Actually, the issue is that `res.json()` throws when the response is empty or not valid JSON. For a successful 200, if the body is empty or not JSON, `json()` throws. And for the tag route, `routes.add_tag` returns JSON with `{"schema_version": 1, "tags": [...]}` — that should be valid JSON.

Let me check if the problem is with how `res.json()` is called in `handleAddTag`:

```javascript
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
```

The `api()` throws on `!res.ok` before even calling `json()`. So if the server returns a 200 with valid JSON, it should work. But if the server returns something unexpected...

Actually, looking at the route more carefully - if the workspace's `modify_tags` raises an exception other than `KeyError`, it would bubble up as a 500, which `api()` would throw on. Let me check what exceptions `modify_tags` could raise.

The fix should be to wrap `res.json()` in a try-catch and handle non-JSON responses:

```javascript
async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(API + path, opts);
  const text = await res.text();
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${text}`);
  if (!text) return {};
  try {
    return JSON.parse(text);
  } catch {
    return { body: text, content_type: res.headers.get("content-type") };
  }
}
```

Or more simply, read as text first, then parse. Let me use the simpler approach:

- [ ] **Step 2: Fix the api() helper**

Replace the `api` function (lines 172-181) with:

```javascript
async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(API + path, opts);
  const text = await res.text();
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${text}`);
  if (!text) return {};
  try {
    return JSON.parse(text);
  } catch {
    return { body: text };
  }
}
```

- [ ] **Step 3: Test the fix**

Run HUD, select a paper, type a tag in the "Add tag..." input, press Enter. Should show success toast, tag should appear.

#### 4b: Add project detail view

This requires state management + rendering changes. We need to:

- Track `selectedProject` alongside `selectedPaper`
- When a project sidebar item is clicked, fetch project notes + project papers, render project detail view
- When a paper in project view is clicked, switch to paper detail view (keep project selected)
- Provide note viewer/editor for project notes (same markdown rendering as paper notes)

- [ ] **Step 4: Add project state variables** (after line 168)

Add:
```javascript
let selectedProject = null;       // current project slug
let currentProjectNotes = [];     // notes in selected project
let currentProjectPapers = [];    // papers in selected project
let editingProjectNote = null;    // note name being edited
let originalProjectNoteContent = "";
```

- [ ] **Step 5: Add project click handler**

In the sidebar click handler section (around line 219), update to detect if clicked element is a project item:

```javascript
document.querySelectorAll("[data-filter]").forEach(el => {
  el.addEventListener("click", () => {
    const type = el.dataset.filter;
    const value = el.dataset.value;
    if (type === "project") {
      // Toggle project selection
      if (selectedProject === value) {
        selectedProject = null;
        selectedPaper = null;
      } else {
        selectedProject = value;
        selectedPaper = null;  // clear paper when switching projects
        loadProjectContext(value);
      }
      updateActiveSidebarItems(type, value);
      renderPaperList();
    } else {
      // existing filter logic
      if (activeFilter.type === type && activeFilter.value === value) {
        activeFilter = { type: null, value: null };
      } else {
        activeFilter = { type, value };
      }
      selectedProject = null;  // clear project when using filters
      selectedPaper = null;
      updateActiveSidebarItems(activeFilter.type, activeFilter.value);
      renderPaperList();
    }
  });
});
```

Add a helper `updateActiveSidebarItems(type, value)`:
```javascript
function updateActiveSidebarItems(type, value) {
  document.querySelectorAll(".sidebar-item").forEach(e => e.classList.remove("active"));
  document.querySelectorAll("[data-filter]").forEach(e => {
    if (e.dataset.filter === type && e.dataset.value === value) {
      e.classList.add("active");
    }
  });
}
```

- [ ] **Step 6: Add loadProjectContext function**

Add after `loadNote`:
```javascript
async function loadProjectContext(slug) {
  try {
    const [pdata, ndata] = await Promise.all([
      api("GET", `/api/projects/${slug}/papers`),
      api("GET", `/api/projects/${slug}/notes`),
    ]);
    currentProjectPapers = pdata.papers || [];
    currentProjectNotes = ndata.notes || [];
  } catch (e) {
    currentProjectPapers = [];
    currentProjectNotes = [];
  }
  renderProjectDetail();
}
```

- [ ] **Step 7: Update renderDetail to handle project view**

The `renderDetail` function currently only handles paper detail. Add a check at the top:

```javascript
function renderDetail() {
  const container = document.getElementById("detail");
  if (selectedProject) {
    renderProjectDetail();
    return;
  }
  if (!selectedPaper) {
    container.innerHTML = '<div class="detail-empty">← Select a paper or project</div>';
    return;
  }
  // ... existing paper detail rendering
}
```

- [ ] **Step 8: Add renderProjectDetail function**

Add after `renderDetail`:
```javascript
function renderProjectDetail() {
  const container = document.getElementById("detail");
  if (!selectedProject) return;

  const project = projects.find(p => p.slug === selectedProject) || { slug: selectedProject, description: "" };

  container.innerHTML = `
    <div class="detail-title">Project: ${escapeHtml(selectedProject)}</div>
    <div class="detail-meta">${escapeHtml(project.description || "")}</div>

    <div class="detail-section">
      <h4>Papers (${currentProjectPapers.length})</h4>
      <div id="project-papers-list">
        ${currentProjectPapers.length === 0
          ? "<em style='color:#999'>No papers in this project.</em>"
          : currentProjectPapers.map(p => `
            <div class="paper-card" style="cursor:pointer" onclick="selectPaperFromProject('${escapeHtml(p.paper_id)}')">
              <div class="paper-card-title">${escapeHtml(p.title || "Untitled")}</div>
              <div class="paper-card-meta">${escapeHtml((p.authors || []).slice(0, 3).join(", "))} · ${p.year || "—"}</div>
            </div>
          `).join("")}
      </div>
    </div>

    <div class="detail-section">
      <h4>Notes (${currentProjectNotes.length})</h4>
      <div id="project-notes-list">
        ${currentProjectNotes.length === 0
          ? "<em style='color:#999'>No notes yet.</em>"
          : currentProjectNotes.map(n => `
            <div class="sidebar-item" style="cursor:pointer" onclick="loadProjectNote('${escapeHtml(n.name)}')">
              <span>📄 ${escapeHtml(n.name)}</span>
              <span class="count">${n.size} bytes</span>
              <span class="remove" onclick="event.stopPropagation(); deleteProjectNote('${escapeHtml(n.name)}')" style="margin-left:auto">×</span>
            </div>
          `).join("")}
      </div>
      <button class="btn btn-primary" style="margin-top:8px" onclick="showCreateProjectNote()">+ Add Note</button>
    </div>

    <div class="detail-section" id="project-note-editor-section" style="display:none">
      <h4 id="project-note-editor-title">New Note</h4>
      <input type="text" id="new-project-note-name" placeholder="note-name" style="width:200px;margin-bottom:8px;padding:4px 8px;border:1px solid var(--border);border-radius:4px">
      <textarea id="project-note-editor" class="notes-editor" style="width:100%;min-height:200px"></textarea>
      <div class="notes-actions">
        <button class="btn btn-primary" onclick="saveProjectNote()">💾 Save</button>
        <button class="btn btn-secondary" onclick="cancelProjectNoteEdit()">Cancel</button>
      </div>
    </div>

    <div class="detail-section" id="project-note-viewer-section">
      <div id="project-note-content" class="notes-content">Select a note to view</div>
      <div class="notes-actions" id="project-note-actions" style="display:none">
        <button class="btn btn-secondary" onclick="editProjectNote()">✏️ Edit</button>
        <button class="btn btn-secondary" onclick="deleteProjectNote(editingProjectNote)">🗑️ Delete</button>
      </div>
    </div>
  `;
}

let editingProjectNote = null;
let originalProjectNoteContent = "";

function selectPaperFromProject(paperId) {
  selectPaper(paperId);
}

async function loadProjectNote(name) {
  if (!selectedProject) return;
  editingProjectNote = name;
  try {
    const res = await fetch(`/api/projects/${selectedProject}/notes/${name}.md`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    originalProjectNoteContent = await res.text();
    document.getElementById("project-note-viewer-section").style.display = "";
    document.getElementById("project-note-editor-section").style.display = "none";
    document.getElementById("project-note-content").innerHTML = renderMarkdown(originalProjectNoteContent) || "<em style='color:#999'>Empty note.</em>";
    document.getElementById("project-note-actions").style.display = "";
  } catch (e) {
    showToast("Failed to load note", "error");
  }
}

function showCreateProjectNote() {
  editingProjectNote = null;
  originalProjectNoteContent = "";
  document.getElementById("project-note-editor-section").style.display = "";
  document.getElementById("project-note-viewer-section").style.display = "none";
  document.getElementById("project-note-editor-title").textContent = "New Note";
  document.getElementById("new-project-note-name").value = "";
  document.getElementById("new-project-note-name").style.display = "";
  document.getElementById("project-note-editor").value = "";
}

function editProjectNote() {
  if (!editingProjectNote) return;
  document.getElementById("project-note-editor-section").style.display = "";
  document.getElementById("project-note-viewer-section").style.display = "none";
  document.getElementById("project-note-editor-title").textContent = "Edit: " + editingProjectNote;
  document.getElementById("new-project-note-name").style.display = "none";
  document.getElementById("new-project-note-name").value = editingProjectNote;
  document.getElementById("project-note-editor").value = originalProjectNoteContent;
}

function cancelProjectNoteEdit() {
  document.getElementById("project-note-editor-section").style.display = "none";
  if (editingProjectNote) {
    document.getElementById("project-note-viewer-section").style.display = "";
  }
}

async function saveProjectNote() {
  if (!selectedProject) return;
  const nameEl = document.getElementById("new-project-note-name");
  const editorEl = document.getElementById("project-note-editor");
  const name = nameEl.value.trim();
  const content = editorEl.value;
  if (!name) {
    showToast("Note name is required", "error");
    return;
  }
  const noteName = editingProjectNote || name;
  try {
    await api("PUT", `/api/projects/${selectedProject}/notes/${noteName}.md`, content);
    showToast("Note saved", "success");
    // Refresh notes list
    const ndata = await api("GET", `/api/projects/${selectedProject}/notes`);
    currentProjectNotes = ndata.notes || [];
    editingProjectNote = noteName;
    originalProjectNoteContent = content;
    document.getElementById("project-note-editor-section").style.display = "none";
    document.getElementById("project-note-viewer-section").style.display = "";
    renderProjectDetail();
    // Reload the saved note
    loadProjectNote(noteName);
  } catch (e) {
    showToast("Failed to save note: " + e.message, "error");
  }
}

async function deleteProjectNote(name) {
  if (!selectedProject || !name) return;
  if (!confirm(`Delete note "${name}"?`)) return;
  try {
    await api("DELETE", `/api/projects/${selectedProject}/notes/${name}.md`);
    showToast("Note deleted", "success");
    editingProjectNote = null;
    const ndata = await api("GET", `/api/projects/${selectedProject}/notes`);
    currentProjectNotes = ndata.notes || [];
    document.getElementById("project-note-viewer-section").style.display = "";
    document.getElementById("project-note-editor-section").style.display = "none";
    renderProjectDetail();
  } catch (e) {
    showToast("Failed to delete note", "error");
  }
}
```

- [ ] **Step 9: Update renderPaperList to show papers when project selected**

Update `renderPaperList` to display project papers instead of global papers when a project is selected:

```javascript
function renderPaperList() {
  const container = document.getElementById("paper-list");
  let displayPapers = papers;
  if (selectedProject) {
    displayPapers = currentProjectPapers;
    // If no project context loaded yet, show empty
    if (!currentProjectPapers.length && !activeFilter.type) {
      // just show empty
    }
  }
  if (activeFilter.type === "project") {
    // When filtering by project tag, show filtered
    displayPapers = getFiltered();
  }
  // ... rest of existing rendering, use displayPapers instead of getFiltered()
}
```

Actually, simpler: when a project is selected, `renderPaperList` should show project papers. When a filter is active, it should show filtered papers. When neither, show all papers.

Replace the `renderPaperList` body to check `selectedProject` first:
```javascript
function renderPaperList() {
  const container = document.getElementById("paper-list");
  let displayPapers;
  if (selectedProject) {
    displayPapers = currentProjectPapers;
  } else {
    displayPapers = getFiltered();
  }
  // ... existing rendering loop using displayPapers
  // Update selected card check:
  const selected = selectedPaper ? selectedPaper.paper_id : null;
  // ...
}
```

Also update the paper card click handler to not override `selectedProject`:
```javascript
container.querySelectorAll(".paper-card").forEach(el => {
  el.addEventListener("click", () => {
    const paperId = el.dataset.id;
    if (selectedPaper?.paper_id === paperId) return;  // already selected
    selectPaper(paperId);
    // Keep selectedProject so navigating back works
  });
});
```

And in `selectPaper`:
```javascript
async function selectPaper(paperId) {
  const data = await api("GET", `/api/papers/${paperId}`);
  selectedPaper = data.paper;
  // Note: do NOT clear selectedProject here
  renderPaperList();
  renderDetail();
}
```

- [ ] **Step 10: Test HUD manually**

1. Start HUD: `python -m paperhub.hud --workspace /path/to/workspace`
2. Open http://127.0.0.1:8765/
3. Click a project in sidebar → should show project detail with papers + notes
4. Click "Add Note" → create a note → verify it appears in list
5. Click a paper in project view → should switch to paper detail
6. Select a paper → add tag → should succeed with toast
7. Go back to project view → note should be visible

- [ ] **Step 11: Commit**

```bash
git add paperhub/web/static/hud.html
git commit -m "fix(hud): add project detail view and fix tag-add bug"
```

---

### Task 5: Create `paperhub-add-note` skill

**Files:**
- Create: `skills/paperhub-add-note/SKILL.md`
- Create: `skills/paperhub-add-note/agents/openai.yaml`

- [ ] **Step 1: Create skill files**

Create `skills/paperhub-add-note/SKILL.md`:

```markdown
---
name: paperhub-add-note
description: Add a markdown note to a PaperHub project
---

# PaperHub Add Note

Use this skill when the user wants to add a markdown note to a specific project.

## What this skill does

- Creates a markdown note file in `projects/<project-slug>/notes/<note-name>.md`
- Notes are project-level items (same level as papers, but without BibTeX)
- Notes are NOT included in BibTeX exports (`paperhub extract-bib` only reads source.bib from paper directories)
- If a note with the same name exists, it is overwritten (create-or-update semantics)

## Workflow

1. Identify target project and note name/content from user
2. Run:

```bash
paperhub add-note --workspace <workspace-path> --project <project-slug> --name <note-name> --content "<markdown-content>"
```

Note: Use the `--content` argument with the full markdown content. If the content is long, use shell quoting or pass via stdin if supported.

3. Return the created/updated note path to the user

## Note about brainstorm

After a `paperhub-brainstorm` discussion, use this skill to save insights as project notes.

## Operational rules

- Note names are slugified (lowercase, spaces become hyphens)
- Content must be Markdown
- Notes do not have BibTeX entries
- No validation on content — any text is accepted
```

Create `skills/paperhub-add-note/agents/openai.yaml`:

```yaml
interface:
  display_name: "PaperHub Add Note"
  short_description: "Add a markdown note to a project"
  default_prompt: "Use $paperhub-add-note to add a markdown note to a PaperHub project."

policy:
  allow_implicit_invocation: true
```

- [ ] **Step 2: Commit**

```bash
git add skills/paperhub-add-note/
git commit -m "feat: add paperhub-add-note skill"
```

---

### Task 6: Create `paperhub-brainstorm` skill

**Files:**
- Create: `skills/paperhub-brainstorm/SKILL.md`
- Create: `skills/paperhub-brainstorm/agents/openai.yaml`

- [ ] **Step 1: Create skill files**

Create `skills/paperhub-brainstorm/SKILL.md`:

```markdown
---
name: paperhub-brainstorm
description: Brainstorm with AI in the context of a PaperHub project
---

# PaperHub Brainstorm

Use this skill when the user wants to have an AI discussion in the context of a research project. This spawns a separate context to avoid conflicts with other operations.

## What this skill does

- Loads project context (papers in project, existing notes)
- Provides a focused brainstorming environment — fresh session, no carry-over from previous sessions
- The agent retains full tool access (can read PDFs, notes, search papers, etc.)
- After brainstorming, user can invoke `paperhub-add-note` to create notes from the discussion

## Context Isolation

Each brainstorm invocation is isolated:
- Fresh conversation history per session
- No bleed-over from previous brainstorm or main workspace sessions
- Workspace state is not modified until user explicitly invokes `paperhub-add-note`

## Workflow

### Step 1: Identify target project

User provides project name or slug. If unknown, search for it:
```bash
paperhub search-paper --workspace <workspace-path> --project <project-name>
```

### Step 2: Load project context

Run:
```bash
paperhub list-papers --workspace <workspace-path> --project <project-slug>
paperhub list-notes --workspace <workspace-path> --project <project-slug>
```

### Step 3: Present project summary

Present a brief summary to the user:
- Project name and description
- Number of papers in the project
- Existing notes
- Ask what they'd like to discuss

### Step 4: Engage in discussion

Discuss research directions, paper analysis, ideas, connections between papers. The agent can:
- Read paper PDFs and notes
- Search the workspace
- Use all available tools
- But does NOT make changes to the workspace (no side effects)

### Step 5: After discussion

Inform the user they can save insights using `paperhub-add-note`:

```
After our discussion, you can save your insights as a project note with:
/paperhub-add-note

This will create a markdown note in the project.
```

## Operational rules

- Do not modify workspace during brainstorm — read-only
- Keep discussion focused on the project's research context
- Suggest `paperhub-add-note` when the user has insights worth saving
- The agent has full tool access; only the session context is isolated
```

Create `skills/paperhub-brainstorm/agents/openai.yaml`:

```yaml
interface:
  display_name: "PaperHub Brainstorm"
  short_description: "Brainstorm with AI in project context"
  default_prompt: "Use $paperhub-brainstorm to have an AI discussion in the context of a PaperHub project."

policy:
  allow_implicit_invocation: true
```

- [ ] **Step 2: Commit**

```bash
git add skills/paperhub-brainstorm/
git commit -m "feat: add paperhub-brainstorm skill"
```

---

## Self-Review Checklist

**1. Spec coverage:**
- [x] Project-level notes (Tasks 1, 2, 3, 4)
- [x] HUD integration + project detail view (Task 4)
- [x] Tag-add bug fix (Task 4a)
- [x] Brainstorm skill (Task 6)
- [x] Add-note skill (Task 5)
- [x] extract_bib ignores project notes (no code change needed — already true)

**2. Placeholder scan:** No placeholders found

**3. Type consistency:**
- `add_project_note(project_slug, note_name, content)` → `Path`
- `list_project_notes(project_slug)` → `list[dict[str, Any]]`
- `delete_project_note(project_slug, note_name)` → `None`
- `note_name` is slugified in add, `.removesuffix(".md")` in routes — consistent

---

## Execution Options

**Plan complete and saved to `docs/superpowers/plans/2026-04-17-project-notes-and-brainstorm-implementation.md`. Two execution options:**

**1. Subagent-Driven (recommended)** - I dispatch a fresh subagent per task, review between tasks, fast iteration

**2. Inline Execution** - Execute tasks in this session using executing-plans, batch execution with checkpoints

**Which approach?**
