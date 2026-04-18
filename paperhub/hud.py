"""paperhub hud — interactive paper browser."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
import webbrowser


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

    workspace_root = Path.cwd()

    from paperhub.web.server import run_server
    if args.open:
        url = f"http://{args.host}:{args.port}"
        webbrowser.open(url)
    run_server(workspace_root, host=args.host, port=args.port)
    return 0
