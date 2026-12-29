"""Local, rights-aware curriculum ingestion and fast Arabic keyword retrieval for Mozaker.

Only files explicitly listed in data/curriculum/manifest.json with
license_confirmed=true are indexed. The importer never scrapes or downloads
textbooks; place only files you are authorized to process in the inbox.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from pathlib import Path
from typing import Any

log = logging.getLogger("mozaker.curriculum")
BASE = Path(__file__).resolve().parent
ROOT = BASE / "data" / "curriculum"
INBOX = ROOT / "inbox"
MANIFEST = ROOT / "manifest.json"
INDEX = ROOT / "chunks.jsonl"
LEGACY_TEXTS = BASE / "data" / "data" / "texts"
CHUNK_CHARS = 1400
OVERLAP = 180

_DIACRITICS_RE = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
_ALEF_RE = re.compile(r"[إأآٱ]")
_WORD_RE = re.compile(r"[\w\u0600-\u06ff]+")

_INDEX_LOCK = threading.Lock()
_INDEX_CACHE: list[dict[str, Any]] = []
_INDEX_SIG: tuple[int, int] | None = None

LEGACY_GRADE_MAP = {
    # Verified against the source files' own syllabus headings.
    "الصف الأول الإعدادي": ("arabic_g1.txt", "كتاب اللغة العربية - الصف الأول الإعدادي (ملف محلي)"),
    "الصف الثالث الابتدائي": ("arabic_g3.txt", "كتاب اللغة العربية - الصف الثالث الابتدائي (ملف محلي)"),
    "الصف الخامس الابتدائي": ("arabic_g4.txt", "كتاب اللغة العربية - الصف الخامس الابتدائي (ملف محلي)"),
    # Unambiguous aliases retained for older clients.
    "الصف الثالث": ("arabic_g3.txt", "كتاب اللغة العربية - الصف الثالث الابتدائي (اسم قديم)"),
    "الصف الخامس": ("arabic_g4.txt", "كتاب اللغة العربية - الصف الخامس الابتدائي (اسم قديم)"),
}


def normalize_arabic(text: str) -> str:
    """Normalize Arabic variants and remove diacritics/tatweel for better retrieval matching."""
    text = _DIACRITICS_RE.sub("", text)
    text = _ALEF_RE.sub("ا", text)
    text = text.replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي").replace("ة", "ه")
    return text.casefold()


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


def _open_pdf(path: Path):
    try:
        import pymupdf
        return pymupdf.open(path)
    except ImportError:
        import fitz  # type: ignore
        return fitz.open(path)


def index_approved_books() -> dict[str, int]:
    """Rebuild the local chunk index from explicitly approved manifest entries."""
    global _INDEX_SIG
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
            doc = _open_pdf(path)
        except Exception:
            log.exception("Could not open approved curriculum document")
            continue
        with doc:
            for page_no, page in enumerate(doc, start=1):
                page_text = page.get_text("text") or ""
                for chunk_no, chunk in enumerate(_split(page_text)):
                    rows.append({
                        "grade": item["grade"].strip(),
                        "subject": item["subject"].strip(),
                        "term": item["term"].strip(),
                        "title": item["title"].strip(),
                        "source_url": item["source_url"].strip(),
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
    with _INDEX_LOCK:
        _INDEX_SIG = None
    return {"documents": documents, "chunks": len(rows)}


def _load_index_rows() -> list[dict[str, Any]]:
    global _INDEX_CACHE, _INDEX_SIG
    if not INDEX.exists():
        return []
    try:
        stat = INDEX.stat()
    except OSError:
        return []
    sig = (stat.st_mtime_ns, stat.st_size)
    with _INDEX_LOCK:
        if _INDEX_SIG == sig:
            return _INDEX_CACHE
        loaded: list[dict[str, Any]] = []
        try:
            with INDEX.open(encoding="utf-8") as source:
                for line in source:
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(row, dict) and isinstance(row.get("text"), str):
                        row["_norm"] = normalize_arabic(row["text"])
                        loaded.append(row)
        except OSError:
            return []
        _INDEX_CACHE = loaded
        _INDEX_SIG = sig
        return _INDEX_CACHE


def has_indexed_curriculum(grade: str, subject: str, term: str | None = None) -> bool:
    for row in _load_index_rows():
        if row.get("grade") == grade and row.get("subject") == subject:
            if term is None or row.get("term") == term:
                return True
    if subject == "اللغة العربية" and grade in LEGACY_GRADE_MAP:
        # Bundled legacy text files contain first-term material only.
        if term is not None and term not in ("الترم الأول", "الفصل الدراسي الأول"):
            return False
        filename, _ = LEGACY_GRADE_MAP[grade]
        return (LEGACY_TEXTS / filename).is_file()
    return False


def _retrieve_legacy_arabic(
    grade: str, query: str, term: str, limit: int
) -> list[dict[str, Any]]:
    if term not in ("الترم الأول", "الفصل الدراسي الأول"):
        return []
    entry = LEGACY_GRADE_MAP.get(grade)
    if not entry:
        return []
    filename, title = entry
    full_path = LEGACY_TEXTS / filename
    if not full_path.is_file():
        return []
    try:
        raw_text = full_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    chunks = _split(raw_text)
    if not chunks:
        return []
    terms = {normalize_arabic(w) for w in _WORD_RE.findall(query) if len(w) > 2}
    scored: list[tuple[int, int, str]] = []
    for idx, chunk in enumerate(chunks):
        norm = normalize_arabic(chunk)
        score = sum(norm.count(t) for t in terms) if terms else 0
        if score:
            scored.append((score, idx, chunk))
    scored.sort(key=lambda item: item[0], reverse=True)
    selected = scored[:limit]
    return [
        {
            "grade": grade,
            "subject": "اللغة العربية",
            "term": "غير محدد",
            "title": title,
            "source_url": "",
            "page": idx + 1,
            "text": chunk,
            "origin": "local_text",
        }
        for _, idx, chunk in selected
    ]


def retrieve_context(
    grade: str,
    subject: str,
    term: str,
    query: str,
    limit: int = 4,
) -> list[dict[str, Any]]:
    bounded_limit = max(1, min(limit, 8))
    terms = {normalize_arabic(w) for w in _WORD_RE.findall(query) if len(w) > 2}
    scored: list[tuple[int, dict[str, Any]]] = []
    for row in _load_index_rows():
        if row.get("grade") != grade or row.get("subject") != subject or row.get("term") != term:
            continue
        haystack = row.get("_norm") or normalize_arabic(row.get("text", ""))
        score = sum(haystack.count(word) for word in terms) if terms else 0
        if score:
            scored.append((score, row))
    if scored:
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            {k: v for k, v in row.items() if k != "_norm"}
            for _, row in scored[:bounded_limit]
        ]
    if subject == "اللغة العربية":
        return _retrieve_legacy_arabic(grade, query, term, bounded_limit)
    return []
