# PaperHub HUD — Design Specification

## Overview

`paperhub hud` launches a lightweight local HTTP server that renders the PaperHub workspace as an interactive web-based paper browser. Users navigate papers, read notes, view PDFs, edit notes, and manage tags — all from a browser window.

## Command Interface

```bash
paperhub hud [OPTIONS]

Options:
  --port INTEGER  Port for HUD server (default: 8765)
  --open         Open browser automatically on launch
  --host TEXT    Host to bind to (default: 127.0.0.1)
  -h, --help     Show help message
```

**Usage:**

```bash
cd /path/to/workspace
paperhub hud                  # default port 8765
paperhub hud --port 9000      # custom port
paperhub hud --open           # auto-open browser
```

## Architecture

### Technology Stack

- **Backend**: Python built-in `http.server` with custom routing (zero extra dependencies)
- **Frontend**: Single-page HTML + Vanilla JavaScript (no framework, no build step)
- **Data access**: Direct filesystem reads/writes on workspace YAML, Markdown, and JSON files
- **Port**: Default 8765, configurable via `--port`

### Project Structure (new files)

```
paperhub/
  cli/
    hud.py                  # New: CLI command implementation
  web/
    static/
      hud.html              # Main HUD page (HTML + embedded CSS/JS)
    server.py               # HTTP server with routing
    routes.py               # Route handlers for API endpoints
```

### Design Principles

- Zero additional Python dependencies (uses `http.server` from stdlib)
- All state read directly from workspace files (no database)
- Write operations update YAML files in-place with safe serialization
- Frontend is a single static HTML file that can be served from anywhere

## Three-Column Layout

```
┌────────────────┬──────────────────────┬─────────────────────────────────┐
│ SIDEBAR        │ PAPER LIST           │ PAPER DETAIL                    │
│ (220px fixed)  │ (flexible, min 300px)│ (flexible, min 400px)           │
│                │                      │                                 │
│ [🔍 Search]    │ [Paper Card]         │ Title: Attention Is All You Need│
│                │ [Paper Card] ←sel    │ Authors: Vaswani et al.         │
│ Projects       │ [Paper Card]         │ Year: 2017                      │
│  🗂️ LLM        │                      │ ─────────────────────────────── │
│  🗂️ CV         │                      │                                 │
│  🗂️ Multimodal │                      │ Abstract:                       │
│                │                      │ The dominant sequence...        │
│ Reading Status │                      │                                 │
│  📥 Inbox      │                      │ Tags: [transformer] [LLM] [✕]    │
│  📖 Reading    │                      │                                 │
│  ✅ Read       │                      │ Status: 📖 reading             │
│                │                      │ Project: 🗂️ LLM                │
│ Tags           │                      │                                 │
│  [tag] [tag]   │                      │ ─────────────────────────────  │
│                │                      │ Notes:                          │
│                │                      │ [inbox.md] [reading-3pass]       │
│                │                      │ [annotations] [summary]         │
│                │                      │                                 │
│                │                      │ [📄 Open PDF] [✏️ Edit]         │
└────────────────┴──────────────────────┴─────────────────────────────────┘
```

### Sidebar (220px fixed)

- **Search**: Text input filtering papers by title/author (client-side)
- **Projects section**: Lists all projects; clicking filters paper list
- **Reading Status section**: Inbox / Reading / Read; clicking filters
- **Tags section**: All unique tags from workspace; clicking filters

### Paper List (flexible, min 300px)

- Displays papers matching current filter (project/status/tag/search)
- Each card shows: title, authors (truncated), year, tags, PDF availability icon
- Click to select → detail panel updates
- Scrollable independent of other columns

### Paper Detail (flexible, min 400px)

- **Header**: Title, authors, year, venue
- **Abstract**: Full abstract text
- **Tags**: Click [✕] to remove, input to add (updates paper.yaml)
- **Status**: Reading status badge (unread/reading/read), click to change
- **Notes tabs**: Four tabs — inbox.md, reading-3pass.md, annotations.md, artifacts/summary.md
  - Click tab to view rendered Markdown content
  - Click "Edit" to switch to textarea mode; save writes back to file
- **Actions**: "Open PDF" button (if hydrated), "Open in Finder" link

## Supported Operations

### 1. Browse Papers

- List all papers with title, authors, year, tags
- Filter by project (sidebar click)
- Filter by reading status (sidebar click)
- Filter by tag (sidebar click)
- Search by title/author (top search box)

### 2. Read Content

- View paper abstract in detail panel
- Read notes files as rendered Markdown
- Open local PDF in browser (if hydrated)
- View PDF metadata (provider, content hash)

### 3. Edit Notes

- Click "Edit" on any notes tab (inbox.md, reading-3pass.md, annotations.md)
- Opens textarea with current file content
- "Save" button writes back to filesystem
- Auto-detects file encoding (UTF-8)
- Graceful error handling if file is locked or unreadable

### 4. Manage Tags

- View current tags on paper in detail panel
- Click [✕] on a tag to remove it (updates `paper.yaml`)
- Type in tag input and press Enter to add (updates `paper.yaml`)
- Tags are stored as a YAML list in `paper.yaml`

### 5. PDF Access

- If paper is `hydrated` (PDF present locally): "Open PDF" button links to served PDF file
- If paper is `dehydrated` or `metadata-only`: button is disabled with tooltip explaining why

## API Endpoints (HTTP JSON API)

The Python server provides a REST-like API at `/api/`:

### Papers

```
GET  /api/papers                      → List all papers (summary)
GET  /api/papers/<paper_id>           → Full paper manifest
GET  /api/papers/<paper_id>/notes/<filename>  → Raw note file content
PUT  /api/papers/<paper_id>/notes/<filename>  → Write note file content
GET  /api/papers/<paper_id>/tags      → Get tags list
POST /api/papers/<paper_id>/tags      → Add a tag (body: {"tag": "name"})
DELETE /api/papers/<paper_id>/tags/<tag> → Remove a tag
```

### Projects

```
GET  /api/projects                    → List all projects
GET  /api/projects/<slug>/papers     → Papers in project
```

### Workspace

```
GET  /api/workspace/info              → Workspace metadata
GET  /api/pdf/<paper_id>/<filename>  → Serve PDF file (if exists)
```

## Data Flow

```
Browser (hud.html)
    │
    │  fetch() / XMLHttpRequest
    ▼
Python HTTP Server (server.py)
    │
    ├──► Static file serving (hud.html, PDF files)
    │
    └──► API routes (routes.py)
              │
              ▼
         Workspace Filesystem
         library/papers/<id>/paper.yaml   ← read/write
         library/papers/<id>/notes/*.md   ← read/write
```

## Error Handling

| Scenario | Behavior |
|----------|----------|
| Paper not found | 404 JSON response |
| File read error | 500 JSON with error message; UI shows toast |
| File write error | 500 JSON; UI shows error; original content preserved |
| PDF not hydrated | Button disabled with "PDF not available locally" tooltip |
| Invalid YAML | Log warning; skip malformed paper; continue loading others |
| Port in use | Print error message with suggestion to try different port |

## File Formats

### Paper Manifest (read/write)

Operations update `paper.yaml` in place using safe YAML serialization that preserves comments and structure where possible. Uses `PyYAML` with `unsafe_load`/`dump` for simplicity (workspace is user-controlled, not untrusted input).

### Notes Files

UTF-8 encoded Markdown. Write operation uses `Path.write_text()` with explicit encoding.

## Testing Considerations

- Backend: Unit tests for each route handler (mock filesystem)
- Frontend: Manual testing via browser; no automated browser tests initially
- Integration: End-to-end test of hud command launch + browser interaction

## Future Extensibility (out of scope for v1)

- Editing paper metadata beyond tags (title, authors, abstract)
- Creating/deleting projects from HUD
- Drag-and-drop paper reordering within projects
- Full-text search index

## Dependencies

No new Python dependencies. Uses:

- `http.server` (stdlib)
- `yaml` (already a PaperHub dependency)
- `pathlib` (stdlib)
- `json` (stdlib)
- `urllib.parse` (stdlib)
