# PaperHub

PaperHub is a repo-first paper workspace. The local repository holds the canonical paper manifests, notes, reading artifacts, and BibTeX sources. Remote sync is app-managed rather than GitHub-managed, and PDFs are hydrated on demand.

To enable real remote backends, create a local-only `.env.paperhub.local` from `.env.example`. The file is ignored by git and is used to supply PostgreSQL and OSS credentials.

## Current foundation

This repository currently provides:
- a cross-platform workspace layout
- canonical paper and project manifest contracts
- CLI entrypoints for import, organization, reading, tagging, searching, and BibTeX export
- on-demand PDF hydration metadata and local hydration/dehydration operations
- a device-durable sync queue/status scaffold for canonical mutations
- a development file-backed metadata mirror and blob mirror for flushing queued sync events
- automatic fallback to file-backed mirrors when real PostgreSQL/OSS runtime config is absent
- retry-aware sync semantics: only contiguous successful events are acked, and failures are recorded under `.paperhub/device/sync/conflicts/`

## Skills (Codex + Claude Code)

This repository also includes repository-local Codex skill packages under `skills/`:
- `paperhub-workspace`
- `paperhub-import-paper`
- `paperhub-organize-paper`
- `paperhub-read-paper`
- `paperhub-tag-modification`
- `paperhub-search-paper`
- `paperhub-extract-bib`
- `paperhub-sync`

These skills are the intended user-facing AI layer. The CLI remains the execution backend.

## Install

Install the PaperHub tool itself into your Python environment:

```bash
python3 -m pip install -e .
```

If `paperhub` is not on your shell `PATH`, either add your user Python bin directory to `PATH` or use:

```bash
python3 -m paperhub.cli ...
```

To install the repo-local skills into both Codex and Claude Code:

```bash
python3 scripts/install_skills.py
```

This deploys skills to `~/.codex/skills/` (Codex) and `~/.claude/skills/` (Claude Code).

## Run

```bash
paperhub init --workspace /path/to/workspace --name "My Library"
paperhub create-project --workspace /path/to/workspace --project llm-systems
paperhub import-paper --workspace /path/to/workspace --bibtex "@article{...}" --project llm-systems
paperhub search-paper --workspace /path/to/workspace --query transformer
paperhub extract-bib --workspace /path/to/workspace --project llm-systems
paperhub sync-status --workspace /path/to/workspace
paperhub sync-push --workspace /path/to/workspace
paperhub sync-remote-status --workspace /path/to/workspace
paperhub sync-conflicts --workspace /path/to/workspace
paperhub sync-retry --workspace /path/to/workspace
paperhub sync-repair --workspace /path/to/workspace --seq 42 --strategy skip
paperhub sync-ack --workspace /path/to/workspace --all
```

## Canonical layout

```text
workspace/
  paperhub.yaml
  library/papers/<paper-id>/
  projects/<project-slug>/
  exports/bib/
  taxonomy/
  .paperhub/device/
  .paperhub/cache/
```
