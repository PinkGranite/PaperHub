from __future__ import annotations

import json
import ssl
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

import certifi

from .bibtex import parse_bibtex_entry


def _fetch(url: str, headers: dict[str, str] | None = None) -> bytes:
    ssl_context = ssl.create_default_context(cafile=certifi.where())
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=20, context=ssl_context) as response:
        return response.read()


def resolve_source(
    *,
    url: str | None = None,
    title: str | None = None,
    bibtex: str | None = None,
) -> dict[str, Any]:
    if bibtex:
        parsed = parse_bibtex_entry(bibtex)
        landing_url = parsed["url"]
        pdf_url = ""
        arxiv_id = parsed["identifiers"].get("arxiv", "")
        if "arxiv.org/abs/" in landing_url:
            arxiv_id = landing_url.rstrip("/").split("/")[-1]
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
        return {
            "provider": "bibtex",
            "title": parsed["title"],
            "authors": parsed["authors"],
            "year": parsed["year"],
            "abstract": parsed["abstract"],
            "url": landing_url,
            "pdf_url": pdf_url,
            "identifiers": {
                **parsed["identifiers"],
                "arxiv": arxiv_id,
            },
            "bibtex": parsed["raw"],
        }
    if url and ("arxiv.org" in url or "abs/" in url):
        return resolve_arxiv(url)
    if title:
        return search_title(title)
    if url:
        return {
            "provider": "manual",
            "title": url,
            "authors": [],
            "year": None,
            "abstract": "",
            "url": url,
            "pdf_url": "",
            "identifiers": {"doi": "", "arxiv": "", "semantic_scholar": "", "dblp": ""},
            "bibtex": "",
        }
    raise ValueError("One of url, title, or bibtex is required")


def resolve_arxiv(url_or_id: str) -> dict[str, Any]:
    arxiv_id = url_or_id.rstrip("/").split("/")[-1].replace(".pdf", "")
    api_url = f"http://export.arxiv.org/api/query?id_list={urllib.parse.quote(arxiv_id)}"
    xml_payload = _fetch(api_url)
    root = ET.fromstring(xml_payload)
    namespace = {"atom": "http://www.w3.org/2005/Atom"}
    entry = root.find("atom:entry", namespace)
    if entry is None:
        raise ValueError("arXiv entry not found")
    title = " ".join((entry.findtext("atom:title", default="", namespaces=namespace) or "").split())
    summary = " ".join((entry.findtext("atom:summary", default="", namespaces=namespace) or "").split())
    authors = [
        " ".join((author.findtext("atom:name", default="", namespaces=namespace) or "").split())
        for author in entry.findall("atom:author", namespace)
    ]
    published = entry.findtext("atom:published", default="", namespaces=namespace) or ""
    year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None
    landing_url = ""
    pdf_url = ""
    for link in entry.findall("atom:link", namespace):
        href = link.attrib.get("href", "")
        title_attr = link.attrib.get("title", "")
        if title_attr == "pdf":
            pdf_url = href
        elif link.attrib.get("rel") == "alternate":
            landing_url = href
    bibtex = (
        f"@article{{{arxiv_id},\n"
        f"  title = {{{title}}},\n"
        f"  author = {{{' and '.join(authors)}}},\n"
        f"  year = {{{year or ''}}},\n"
        f"  url = {{{landing_url}}}\n"
        f"}}"
    )
    return {
        "provider": "arxiv",
        "title": title,
        "authors": authors,
        "year": year,
        "abstract": summary,
        "url": landing_url,
        "pdf_url": pdf_url,
        "identifiers": {"doi": "", "arxiv": arxiv_id, "semantic_scholar": "", "dblp": ""},
        "bibtex": bibtex,
    }


def search_title(title: str) -> dict[str, Any]:
    encoded = urllib.parse.quote(title)
    sources = [
        (
            "semanticscholar",
            f"https://api.semanticscholar.org/graph/v1/paper/search?query={encoded}&limit=1&fields=title,authors,year,abstract,url,openAccessPdf,externalIds",
        ),
        (
            "dblp",
            f"https://dblp.org/search/publ/api?q={encoded}&h=1&format=json",
        ),
        (
            "arxiv",
            f"http://export.arxiv.org/api/query?search_query=all:{encoded}&start=0&max_results=1",
        ),
    ]
    for provider, source in sources:
        try:
            if provider == "semanticscholar":
                payload = json.loads(_fetch(source, headers={"User-Agent": "PaperHub/0.1"}))
                items = payload.get("data", [])
                if not items:
                    continue
                item = items[0]
                return {
                    "provider": provider,
                    "title": item.get("title", title),
                    "authors": [author.get("name", "") for author in item.get("authors", []) if author.get("name")],
                    "year": item.get("year"),
                    "abstract": item.get("abstract", ""),
                    "url": item.get("url", ""),
                    "pdf_url": (item.get("openAccessPdf") or {}).get("url", ""),
                    "identifiers": {
                        "doi": (item.get("externalIds") or {}).get("DOI", ""),
                        "arxiv": (item.get("externalIds") or {}).get("ArXiv", ""),
                        "semantic_scholar": item.get("paperId", ""),
                        "dblp": "",
                    },
                    "bibtex": "",
                }
            if provider == "dblp":
                payload = json.loads(_fetch(source))
                hits = (((payload.get("result") or {}).get("hits") or {}).get("hit")) or []
                if not hits:
                    continue
                hit = hits[0]["info"]
                authors_field = hit.get("authors", {}).get("author", [])
                if isinstance(authors_field, str):
                    authors = [authors_field]
                else:
                    authors = [author.get("text", "") if isinstance(author, dict) else str(author) for author in authors_field]
                return {
                    "provider": provider,
                    "title": hit.get("title", title),
                    "authors": [author for author in authors if author],
                    "year": int(hit["year"]) if str(hit.get("year", "")).isdigit() else None,
                    "abstract": "",
                    "url": hit.get("url", ""),
                    "pdf_url": "",
                    "identifiers": {"doi": hit.get("doi", ""), "arxiv": "", "semantic_scholar": "", "dblp": hit.get("key", "")},
                    "bibtex": "",
                }
            if provider == "arxiv":
                return resolve_arxiv_title(source)
        except Exception:
            continue
    return {
        "provider": "manual",
        "title": title,
        "authors": [],
        "year": None,
        "abstract": "",
        "url": "",
        "pdf_url": "",
        "identifiers": {"doi": "", "arxiv": "", "semantic_scholar": "", "dblp": ""},
        "bibtex": "",
    }


def resolve_arxiv_title(api_url: str) -> dict[str, Any]:
    root = ET.fromstring(_fetch(api_url))
    namespace = {"atom": "http://www.w3.org/2005/Atom"}
    entry = root.find("atom:entry", namespace)
    if entry is None:
        raise ValueError("arXiv search returned no entry")
    title = " ".join((entry.findtext("atom:title", default="", namespaces=namespace) or "").split())
    summary = " ".join((entry.findtext("atom:summary", default="", namespaces=namespace) or "").split())
    authors = [
        " ".join((author.findtext("atom:name", default="", namespaces=namespace) or "").split())
        for author in entry.findall("atom:author", namespace)
    ]
    published = entry.findtext("atom:published", default="", namespaces=namespace) or ""
    year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None
    entry_id = entry.findtext("atom:id", default="", namespaces=namespace) or ""
    arxiv_id = entry_id.rstrip("/").split("/")[-1]
    pdf_url = ""
    for link in entry.findall("atom:link", namespace):
        if link.attrib.get("title") == "pdf":
            pdf_url = link.attrib.get("href", "")
    return {
        "provider": "arxiv",
        "title": title,
        "authors": authors,
        "year": year,
        "abstract": summary,
        "url": entry_id,
        "pdf_url": pdf_url,
        "identifiers": {"doi": "", "arxiv": arxiv_id, "semantic_scholar": "", "dblp": ""},
        "bibtex": "",
    }


def download_file(url: str, destination: str) -> None:
    data = _fetch(url, headers={"User-Agent": "PaperHub/0.1"})
    with open(destination, "wb") as handle:
        handle.write(data)
