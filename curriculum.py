"""Local, rights-aware curriculum ingestion and retrieval for Mozaker.

Only files explicitly listed in data/curriculum/manifest.json with
license_confirmed=true are indexed. The importer never scrapes or downloads
textbooks; place only files you are authorized to process in the inbox.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any

import fitz

log = logging.getLogger("mozaker.curriculum")
BASE = Path(__file__).resolve().parent
ROOT = BASE / "data" / "curriculum"
INBOX = ROOT / "inbox"
MANIFEST = ROOT / "manifest.json"
INDEX = ROOT / "chunks.jsonl"
CHUNK_CHARS = 1400
OVERLAP = 180


def _safe_file(relative: str) -> Path:
    candidate = (INBOX / relative).resolve()
    if INBOX.resolve() not in candidate.parents or not candidate.is_file():
        raise ValueError("Invalid curriculum file path")
    return candidate


def _split(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = min(len(text), start + CHUNK_CHARS)
        if end < len(text):
            boundary = text.rfind(" ", start + CHUNK_CHARS // 2, end)
            if boundary > start:
                end = boundary
        chunk = text[start:end].strip()
        if len(chunk) >= 80:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(start + 1, end - OVERLAP)
    return chunks


def index_approved_books() -> dict[str, int]:
    """Rebuild the local chunk index from explicitly approved manifest entries."""
    INBOX.mkdir(parents=True, exist_ok=True)
    if not MANIFEST.exists():
        return {"documents": 0, "chunks": 0}
    try:
        entries = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("curriculum manifest is invalid") from exc
    if not isinstance(entries, list):
        raise ValueError("curriculum manifest must be a list")

    rows: list[dict[str, Any]] = []
    documents = 0
    for item in entries:
        if not isinstance(item, dict) or item.get("license_confirmed") is not True:
            continue
        required = ("file", "grade", "subject", "term", "title", "source_url")
        if any(not isinstance(item.get(key), str) or not item[key].strip() for key in required):
            log.warning("Skipping curriculum entry with missing metadata")
            continue
        try:
            path = _safe_file(item["file"])
            if path.suffix.lower() != ".pdf":
                log.warning("Skipping non-PDF curriculum file: %s", path.name)
                continue
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            doc = fitz.open(path)
        except Exception:
            log.exception("Could not open approved curriculum document")
            continue
        with doc:
            for page_no, page in enumerate(doc, start=1):
                page_text = page.get_text("text") or ""
                for chunk_no, chunk in enumerate(_split(page_text)):
                    rows.append({
                        "grade": item["grade"],
                        "subject": item["subject"],
                        "term": item["term"],
                        "title": item["title"],
                        "source_url": item["source_url"],
                        "page": page_no,
                        "chunk": chunk_no,
                        "sha256": digest,
                        "text": chunk,
                    })
        documents += 1

    INDEX.parent.mkdir(parents=True, exist_ok=True)
    temp = INDEX.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
    temp.replace(INDEX)
    return {"documents": documents, "chunks": len(rows)}


def retrieve_context(grade: str, subject: str, term: str, query: str, limit: int = 4) -> list[dict[str, Any]]:
    if not INDEX.exists():
        return []
    terms = {w.casefold() for w in re.findall(r"[\w\u0600-\u06ff]+", query) if len(w) > 2}
    scored = []
    with INDEX.open(encoding="utf-8") as source:
        for line in source:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("grade") != grade or row.get("subject") != subject or row.get("term") != term:
                continue
            body = row.get("text", "")
            haystack = body.casefold()
            score = sum(haystack.count(term_word) for term_word in terms)
            if score:
                scored.append((score, row))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [row for _, row in scored[:max(1, min(limit, 8))]]
