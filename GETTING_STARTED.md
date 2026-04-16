# Getting Started

This guide is for users who want to operate PaperHub through Codex skills instead of raw CLI commands.

## 1. Clone the repository

```bash
git clone <repo-url> PaperHub
cd PaperHub
```

## 2. Install the PaperHub tool

Install the tool itself so the `paperhub` command is available everywhere:

```bash
python3 -m pip install -e .
```

If the `paperhub` command is not found afterwards, add your user Python bin directory to `PATH`, or use:

```bash
python3 -m paperhub.cli ...
```

## 3. Install the PaperHub skills

Then run:

```bash
python3 scripts/install_skills.py
```

This installs the repository-local skills into both Codex and Claude Code:

```text
~/.codex/skills/          (Codex)
~/.claude/skills/         (Claude Code)
```

If `CODEX_HOME` is set, the Codex path becomes `$CODEX_HOME/skills/`.

## 4. Verify skill installation

You can check that the skills are present with:

```bash
find ~/.claude/skills ~/.codex/skills -maxdepth 1 -type d -name 'paperhub-*' 2>/dev/null | sort
```

You should see 8 skills in both locations:

- `paperhub-workspace`
- `paperhub-import-paper`
- `paperhub-organize-paper`
- `paperhub-read-paper`
- `paperhub-tag-modification`
- `paperhub-search-paper`
- `paperhub-extract-bib`
- `paperhub-sync`

## 5. Configure real sync backends

Copy the example config:

```bash
cp .env.example .env.paperhub.local
```

Then fill in `.env.paperhub.local` with your PostgreSQL and OSS values.

This file is local-only and ignored by git.

## 6. Create your first PaperHub workspace

In Claude Code or Codex, say:

```
/paperhub-workspace
```

Or in Codex:

```
$paperhub-workspace
```

Follow the skill prompts to create a workspace named "My Papers" at `~/PaperHubLibrary`.

This creates your actual paper library at `~/PaperHubLibrary`.
That workspace is separate from this tool repository.

## 7. Create a research project

In Claude Code or Codex:

```
/paperhub-workspace
```

Follow the prompts to create a research project named `llm-agents`.

## 8. Import your first paper

In Claude Code or Codex:

```
/paperhub-import-paper
```

Follow the prompts to import a paper by URL, title, or BibTeX into the `llm-agents` project.

## 9. Search and organize

Search:

```
/paperhub-search-paper
```

Organize:

```
/paperhub-organize-paper
```

Tags:

```
/paperhub-tag-modification
```

## 10. Read and export

Generate reading notes:

```
/paperhub-read-paper
```

Export BibTeX:

```
/paperhub-extract-bib
```

## 11. Sync and recover

Push changes:

```
/paperhub-sync
```

Follow the prompts to show sync status, inspect conflicts, or retry failures.

## User model

Keep these ideas in mind:

- A paper has one canonical home under `library/papers/<paper-id>/`
- Projects are logical views, not the physical storage location
- Metadata syncs first
- PDFs are hydrated on demand
- GitHub is not your paper data transport
- Skills are the main user interface; the CLI is the execution backend
