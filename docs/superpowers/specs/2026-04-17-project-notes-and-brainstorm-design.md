# Project Notes, HUD Integration, and Brainstorm Design

> **Status:** Draft — pending user review

## Overview

This spec covers three related capabilities:
1. **Project-level markdown notes** — notes that live at the project level (not attached to any paper), not extracted by `extract_bib`
2. **HUD integration** — fix tag-add bug, add project detail view to HUD, make project notes viewable/editable in HUD
3. **Brainstorm skill** — separate-context AI discussion with project context, save notes via `paperhub-add-note`

---

## Part 1: Project Notes (Data Model & CLI)

### Storage Layout

```
projects/<project-slug>/
├── project.yaml
├── membership.yaml
└── notes/
    ├── overview.md        # Auto-created on project init (already exists)
    └── <note-name>.md    # User-created notes
```

- Notes are Markdown files in `projects/<slug>/notes/`
- Note names are slugified (no spaces, lowercase, hyphens)
- No BibTeX entry — notes are excluded from `extract_bib` (it only reads `source.bib` from paper dirs)

### Workspace Methods

Added to `workspace.py`:

```python
def add_project_note(self, project_slug: str, note_name: str, content: str) -> Path
def list_project_notes(self, project_slug: str) -> list[dict[str, Any]]  # returns [{name, path, size, modified}]
def delete_project_note(self, project_slug: str, note_name: str) -> None
def update_project_note(self, project_slug: str, note_name: str, content: str) -> Path  # alias for add (overwrite)
```

Each method appends a sync event (`project.note.created`, `project.note.deleted`, `project.note.updated`).

### CLI Commands

```
paperhub add-note    --workspace <path> --project <slug> --name <name> --content <markdown>
paperhub list-notes  --workspace <path> --project <slug>
paperhub delete-note --workspace <path> --project <slug> --name <name>
```

`add-note` creates or overwrites the note. Note name is slugified (spaces → hyphens, lowercased).

---

## Part 2: HUD Integration

### Current State

- Sidebar: projects (filter only), reading status, tags
- Left panel: paper list
- Right panel: paper detail + per-paper notes
- Clicking a project in sidebar filters the paper list — no project detail view

### Bug: Add Tag Failure

**Symptom:** Adding a tag to a paper shows "Failed to add tag" toast.

**Root cause investigation (to be confirmed during implementation):**
The `api()` helper in `hud.html` calls `res.json()` without checking content-type. If the server returns a 400 with a JSON error body, `res.ok` is false so we throw before parsing. But if `res.json()` itself throws (malformed JSON), the catch in `handleAddTag` would show "Failed to add tag".

**Fix:** Add content-type check before parsing JSON response.

**Additionally:** After fixing, ensure the global `allTags` array and sidebar tag list are refreshed after a tag is added, so the new tag appears in the sidebar filter.

### New: Project Detail View

When user clicks a project in the sidebar (not a filter chip — an actual project item), the detail panel switches to a **project detail view**:

- **Header:** Project name + description
- **Sections:**
  - Papers in this project (list, clickable → switches back to paper detail)
  - Notes in this project (list with clickable items → opens note viewer/editor)
  - "Add Note" button → inline note creation

**State machine for detail panel:**

```
selectedPaper = null, selectedProject = null → "Select a paper or project"
selectedPaper != null                        → paper detail view
selectedProject != null                      → project detail view
```

Both can be active simultaneously — selecting a paper from project view keeps project selected.

### New HUD Routes

```
GET    /api/projects/<slug>/notes              → list project notes
GET    /api/projects/<slug>/notes/<name>.md   → get note content
PUT    /api/projects/<slug>/notes/<name>.md    → create/update note
POST   /api/projects/<slug>/notes             → create note (body: {name, content})
DELETE /api/projects/<slug>/notes/<name>.md   → delete note
```

Note: We use PUT for create-or-update to keep it simple. `POST /api/projects/<slug>/notes` with `{name, content}` as JSON body for explicit creation.

### HUD Frontend Changes

**State:**
```javascript
let selectedPaper = null;      // current paper (for paper detail)
let selectedProject = null;    // current project (for project detail)
let currentProjectNotes = [];  // notes in selected project
```

**Sidebar project click:**
- Sets `selectedProject = slug` (toggle off if same)
- Clears `selectedPaper`
- Calls `GET /api/projects/<slug>/notes` → stores in `currentProjectNotes`
- Renders project detail view in detail panel

**Project detail view (detail panel):**
```
<h2>Project: {project name}</h2>
<p>{description}</p>

<h3>Papers</h3>
<div>{list of papers — clickable}</div>

<h3>Notes</h3>
<div>{list of note names — clickable to view/edit}</div>
<button onclick="createProjectNote()">+ Add Note</button>

<div id="project-notes-content"></div>
<textarea id="project-note-editor" style="display:none"></textarea>
<button id="save-project-note-btn" onclick="saveProjectNote()">Save</button>
```

**Note viewer/editor** uses the same markdown rendering (marked.js) as paper notes.

---

## Part 3: Brainstorm Skill

### Purpose

A separate-context AI discussion session in the context of a specific project. Avoids conflicts with main workspace operations.

### Skill: `paperhub-brainstorm`

**Location:** `skills/paperhub-brainstorm/`

**Workflow:**
1. Identify target project (user provides project slug or name)
2. Load project context:
   ```
   paperhub list-papers --workspace <ws> --project <slug>
   paperhub list-notes --workspace <ws> --project <slug>
   ```
3. Present conversation with project summary
4. Engage in discussion
5. After discussion: remind user they can use `paperhub-add-note` to save insights

**Context isolation:** Each brainstorm invocation is fresh — no carry-over from previous sessions. The agent retains full tool access (can read PDFs, notes, search papers, etc.), but the session is isolated from the main workspace's conversation history and any side effects. No changes are made to the workspace until the user explicitly invokes `paperhub-add-note`.

### Skill: `paperhub-add-note`

**Location:** `skills/paperhub-add-note/`

**Workflow:**
1. User provides: project slug, note name, content
2. Run CLI: `paperhub add-note --workspace <ws> --project <slug> --name <name> --content "<markdown>"`
3. Return created note path

**No brainstorm dependency:** Can be used standalone or after brainstorm.

---

## Architecture Summary

```
CLI                          Workspace                   HUD
──────────────────────────   ────────────────────────    ──────────────────────────
add-note ──────────────────► add_project_note()
list-notes ─────────────────► list_project_notes()
delete-note ────────────────► delete_project_note()

                               routes.py                  hud.html
                               ─────────                  ─────────
get_project_notes ◄────────── GET /projects/…/notes       project detail view
get_project_note  ◄────────── GET /projects/…/notes/…
put_project_note  ◄────────── PUT /projects/…/notes/…
delete_project_note ◄──────── DELETE /projects/…/notes/…

Skills: paperhub-brainstorm, paperhub-add-note (invoke CLI internally)
```

---

## Files to Modify/Create

### Modify
- `paperhub/workspace.py` — add project note methods
- `paperhub/cli.py` — add `add-note`, `list-notes`, `delete-note` commands
- `paperhub/web/routes.py` — add project note routes
- `paperhub/web/server.py` — add route dispatch for project notes
- `paperhub/web/static/hud.html` — project detail view, tag bug fix

### Create
- `skills/paperhub-brainstorm/SKILL.md`
- `skills/paperhub-brainstorm/agents/openai.yaml`
- `skills/paperhub-add-note/SKILL.md`
- `skills/paperhub-add-note/agents/openai.yaml`

---

## Testing

1. **CLI:** `pytest tests/test_cli.py` — add-note, list-notes, delete-note
2. **Workspace:** `pytest tests/test_workspace.py` — add/list/delete project notes
3. **HUD tag bug:** Manual test — open HUD, select paper, add tag, verify toast success
4. **HUD project notes:** Manual test — select project, view notes, create/edit/delete note

---

## Open Questions

1. **Note name uniqueness:** Should note names be unique within a project? (Yes — use filename as key, overwrite on duplicate name)
2. **Note name format:** User provides free-form name, we slugify. Acceptable?
