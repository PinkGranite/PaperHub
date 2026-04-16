from __future__ import annotations

import hashlib
import re
from typing import Any


ENTRY_RE = re.compile(r"@(?P<kind>\w+)\s*\{\s*(?P<key>[^,]+)\s*,(?P<body>.*)\}\s*$", re.DOTALL)
FIELD_RE = re.compile(r"(?P<name>\w+)\s*=\s*(?P<value>\{(?:[^{}]|\{[^{}]*\})*\}|\".*?\"),?", re.DOTALL)


def parse_bibtex_entry(raw: str) -> dict[str, Any]:
    match = ENTRY_RE.search(raw.strip())
    if not match:
        raise ValueError("Unsupported BibTeX input")
    fields: dict[str, str] = {}
    for field_match in FIELD_RE.finditer(match.group("body")):
        name = field_match.group("name").strip().lower()
        value = field_match.group("value").strip().strip(",")
        if value.startswith("{") and value.endswith("}"):
            value = value[1:-1]
        elif value.startswith('"') and value.endswith('"'):
            value = value[1:-1]
        fields[name] = " ".join(value.split())
    authors = [part.strip() for part in fields.get("author", "").split(" and ") if part.strip()]
    title = fields.get("title", "")
    year = fields.get("year", "")
    identifiers = {
        "doi": fields.get("doi", ""),
        "arxiv": fields.get("eprint", "") or fields.get("archiveprefix", ""),
        "semantic_scholar": "",
        "dblp": "",
    }
    return {
        "entry_type": match.group("kind").lower(),
        "citation_key": match.group("key").strip(),
        "fields": fields,
        "title": title,
        "authors": authors,
        "year": int(year) if year.isdigit() else None,
        "abstract": fields.get("abstract", ""),
        "url": fields.get("url", ""),
        "identifiers": identifiers,
        "raw": raw.strip(),
    }


def slugify(value: str) -> str:
    lowered = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return lowered or "paper"


def stable_paper_id(title: str, authors: list[str], year: int | None, identifiers: dict[str, str]) -> str:
    identity_source = (
        identifiers.get("doi")
        or identifiers.get("arxiv")
        or identifiers.get("semantic_scholar")
        or identifiers.get("dblp")
        or "|".join([title.strip().lower(), ",".join(a.lower() for a in authors), str(year or "")])
    )
    digest = hashlib.sha256(identity_source.encode("utf-8")).hexdigest()[:16]
    return f"ph_{digest}"


def format_bibtex(entries: list[str]) -> str:
    normalized = sorted(entry.strip() for entry in entries if entry.strip())
    return "\n\n".join(normalized) + ("\n" if normalized else "")
