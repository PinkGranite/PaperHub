from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from .workspace import Workspace


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="paperhub")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init")
    init_parser.add_argument("--workspace", required=True)
    init_parser.add_argument("--name", required=True)

    create_project = subparsers.add_parser("create-project")
    create_project.add_argument("--workspace", required=True)
    create_project.add_argument("--project", required=True)

    import_paper = subparsers.add_parser("import-paper")
    import_paper.add_argument("--workspace", required=True)
    import_paper.add_argument("--url")
    import_paper.add_argument("--title")
    import_paper.add_argument("--bibtex")
    import_paper.add_argument("--bibtex-file")
    import_paper.add_argument("--project")
    import_paper.add_argument("--tag", action="append", default=[])
    import_paper.add_argument("--download-pdf", action="store_true")

    organize_paper = subparsers.add_parser("organize-paper")
    organize_paper.add_argument("--workspace", required=True)
    organize_paper.add_argument("--paper-id", required=True)
    organize_paper.add_argument("--add-project", action="append", default=[])
    organize_paper.add_argument("--remove-project", action="append", default=[])
    organize_paper.add_argument("--reading-status")
    organize_paper.add_argument("--organization-status")
    organize_paper.add_argument("--paper-type")
    organize_paper.add_argument("--pdf-action", choices=["none", "hydrate", "dehydrate"], default="none")

    read_paper = subparsers.add_parser("read-paper")
    read_paper.add_argument("--workspace", required=True)
    read_paper.add_argument("--paper-id", required=True)
    read_paper.add_argument("--mode", choices=["pass1", "pass2", "pass3", "full"], default="full")

    tag_modification = subparsers.add_parser("tag-modification")
    tag_modification.add_argument("--workspace", required=True)
    tag_modification.add_argument("--paper-id", required=True)
    tag_modification.add_argument("--add", action="append", default=[])
    tag_modification.add_argument("--remove", action="append", default=[])
    tag_modification.add_argument("--project")

    search_paper = subparsers.add_parser("search-paper")
    search_paper.add_argument("--workspace", required=True)
    search_paper.add_argument("--query")
    search_paper.add_argument("--tag")
    search_paper.add_argument("--project")

    extract_bib = subparsers.add_parser("extract-bib")
    extract_bib.add_argument("--workspace", required=True)
    extract_bib.add_argument("--project")
    extract_bib.add_argument("--paper-id")
    extract_bib.add_argument("--output-name")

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

    list_papers = subparsers.add_parser("list-papers")
    list_papers.add_argument("--workspace", required=True)
    list_papers.add_argument("--project")

    sync_status = subparsers.add_parser("sync-status")
    sync_status.add_argument("--workspace", required=True)

    sync_ack = subparsers.add_parser("sync-ack")
    sync_ack.add_argument("--workspace", required=True)
    sync_ack.add_argument("--all", action="store_true")
    sync_ack.add_argument("--upto-seq", type=int)

    sync_push = subparsers.add_parser("sync-push")
    sync_push.add_argument("--workspace", required=True)
    sync_push.add_argument("--limit", type=int)

    remote_status = subparsers.add_parser("sync-remote-status")
    remote_status.add_argument("--workspace", required=True)

    sync_conflicts = subparsers.add_parser("sync-conflicts")
    sync_conflicts.add_argument("--workspace", required=True)

    sync_retry = subparsers.add_parser("sync-retry")
    sync_retry.add_argument("--workspace", required=True)
    sync_retry.add_argument("--seq", type=int)
    sync_retry.add_argument("--limit", type=int)
    sync_retry.add_argument("--max-retries", type=int, default=3)

    sync_repair = subparsers.add_parser("sync-repair")
    sync_repair.add_argument("--workspace", required=True)
    sync_repair.add_argument("--seq", type=int, required=True)
    sync_repair.add_argument("--strategy", choices=["skip", "clear"], default="skip")

    sync_pull = subparsers.add_parser("sync-pull")
    sync_pull.add_argument("--workspace", required=True)
    sync_pull.add_argument("--force", action="store_true")
    sync_pull.add_argument("--artifact-type", choices=["workspace", "project", "paper", "membership"])

    hud_parser = subparsers.add_parser("hud")
    from paperhub.hud import build_parser as hud_build_parser
    hud_build_parser(hud_parser)

    return parser


def _find_python() -> str:
    """Find a suitable Python interpreter."""
    return subprocess.check_output(["python3", "-c", "import sys; print(sys.executable)"], text=True).strip()


def _find_paperhub_repo() -> Path | None:
    """Find the PaperHub development repo from the currently installed package."""
    try:
        import paperhub
        repo_root = Path(paperhub.__file__).parent.parent
        if (repo_root / "pyproject.toml").exists():
            return repo_root
    except ImportError:
        pass
    return None


def _setup_workspace_venv(workspace_root: Path) -> None:
    """Create a virtual environment and install PaperHub with SSL certs."""
    import shutil

    venv_path = workspace_root / ".venv"
    python = _find_python()

    print(f"Creating virtual environment at {venv_path}...", file=__import__("sys").stderr)
    subprocess.run([python, "-m", "venv", str(venv_path)], check=True)

    pip = str(venv_path / "bin" / "pip")
    pip_ssl = [pip, "install", "--trusted-host", "pypi.org", "--trusted-host", "files.pythonhosted.org"]

    print("Installing certifi...", file=__import__("sys").stderr)
    subprocess.run([*pip_ssl, "certifi"], check=True)

    repo = _find_paperhub_repo()
    if repo:
        print(f"Installing PaperHub from {repo}...", file=__import__("sys").stderr)
        subprocess.run([*pip_ssl, "-e", str(repo)], check=True)

        # Copy .env.paperhub.local if it exists in the development repo
        env_source = repo / ".env.paperhub.local"
        env_dest = workspace_root / ".env.paperhub.local"
        if env_source.exists():
            shutil.copy2(env_source, env_dest)
            print(f"Copied sync configuration to {env_dest}", file=__import__("sys").stderr)
            print("Configure real sync backends by editing this file.", file=__import__("sys").stderr)
    else:
        print("Warning: Could not find PaperHub development repo. Install manually with:", file=__import__("sys").stderr)
        print(f"  {pip} install paperhub", file=__import__("sys").stderr)

    print(f"Virtual environment ready. Activate with: source {venv_path}/bin/activate", file=__import__("sys").stderr)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "hud":
        from paperhub.hud import main as hud_main
        return hud_main(["--port", str(args.port), "--host", args.host, "--open"] if args.open else [])

    workspace = Workspace(Path(args.workspace))

    if args.command == "init":
        print(json.dumps(workspace.init(args.name), indent=2))
        _setup_workspace_venv(workspace.root)
        return 0
    if args.command == "create-project":
        print(workspace.create_project(args.project))
        return 0
    if args.command == "import-paper":
        bibtex = args.bibtex
        if args.bibtex_file:
            bibtex = Path(args.bibtex_file).read_text(encoding="utf-8")
        manifest = workspace.import_paper(
            url=args.url,
            title=args.title,
            bibtex=bibtex,
            project=args.project,
            tags=args.tag,
            download_pdf=args.download_pdf,
        )
        print(json.dumps(manifest, indent=2))
        return 0
    if args.command == "organize-paper":
        manifest = workspace.organize_paper(
            paper_id=args.paper_id,
            add_projects=args.add_project,
            remove_projects=args.remove_project,
            reading_status=args.reading_status,
            organization_status=args.organization_status,
            paper_type=args.paper_type,
            pdf_action=args.pdf_action,
        )
        print(json.dumps(manifest, indent=2))
        return 0
    if args.command == "read-paper":
        print(workspace.read_paper(args.paper_id, args.mode))
        return 0
    if args.command == "tag-modification":
        result = workspace.modify_tags(
            paper_id=args.paper_id,
            add=args.add,
            remove=args.remove,
            project=args.project,
        )
        print(json.dumps(result, indent=2))
        return 0
    if args.command == "search-paper":
        print(json.dumps(workspace.search_papers(query=args.query, tag=args.tag, project=args.project), indent=2))
        return 0
    if args.command == "extract-bib":
        print(workspace.extract_bib(project=args.project, paper_id=args.paper_id, output_name=args.output_name))
        return 0
    if args.command == "add-note":
        ws = Workspace(Path(args.workspace))
        path = ws.add_project_note(args.project, args.name, args.content)
        print(f"Note created: {path}")
        return 0
    if args.command == "list-notes":
        ws = Workspace(Path(args.workspace))
        notes = ws.list_project_notes(args.project)
        for note in notes:
            print(f"{note['name']}: {note['path']} ({note['size']} bytes)")
        return 0
    if args.command == "delete-note":
        ws = Workspace(Path(args.workspace))
        ws.delete_project_note(args.project, args.name)
        print(f"Note deleted from project {args.project}")
        return 0
    if args.command == "list-papers":
        ws = Workspace(Path(args.workspace))
        papers = ws.list_papers(project=args.project) if args.project else ws.list_papers()
        for paper in papers:
            title = paper.get("title", paper.get("paper_id", "Untitled"))
            print(f"{paper['paper_id']}: {title}")
        return 0
    if args.command == "sync-status":
        print(json.dumps(workspace.sync_status(), indent=2))
        return 0
    if args.command == "sync-ack":
        print(json.dumps(workspace.ack_sync(upto_seq=args.upto_seq, all_pending=args.all), indent=2))
        return 0
    if args.command == "sync-push":
        print(json.dumps(workspace.push_sync(limit=args.limit), indent=2))
        return 0
    if args.command == "sync-remote-status":
        print(json.dumps(workspace.remote_status(), indent=2))
        return 0
    if args.command == "sync-conflicts":
        print(json.dumps(workspace.sync_conflicts(), indent=2))
        return 0
    if args.command == "sync-retry":
        print(json.dumps(workspace.sync_retry(seq=args.seq, limit=args.limit, max_retries=args.max_retries), indent=2))
        return 0
    if args.command == "sync-repair":
        print(json.dumps(workspace.sync_repair(seq=args.seq, strategy=args.strategy), indent=2))
        return 0
    if args.command == "sync-pull":
        print(json.dumps(workspace.pull_sync(artifact_type=args.artifact_type, force=args.force), indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
