"""Tests for paperhub hud CLI."""
from __future__ import annotations
from paperhub.cli.hud import build_parser


def test_hud_parser_defaults():
    parser = build_parser()
    args = parser.parse_args([])
    assert args.port == 8765
    assert args.host == "127.0.0.1"
    assert args.open is False


def test_hud_parser_custom():
    parser = build_parser()
    args = parser.parse_args(["--port", "9000", "--host", "0.0.0.0", "--open"])
    assert args.port == 9000
    assert args.host == "0.0.0.0"
    assert args.open is True
