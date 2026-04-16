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
    from paperhub.workspace import Workspace
    from pathlib import Path
    import webbrowser

    workspace_root = Path.cwd()
    ws = Workspace(workspace_root)
    ws.require_initialized()

    from paperhub.web.server import run_server
    if args.open:
        url = f"http://{args.host}:{args.port}"
        webbrowser.open(url)
    run_server(ws, host=args.host, port=args.port)
    return 0
