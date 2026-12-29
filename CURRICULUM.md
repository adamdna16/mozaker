# Curriculum ingestion (2026–2027)

Mozaker's exam catalog covers grades 1–6 primary, 1–3 preparatory, and 1–3 secondary. The catalog lists selectable subjects and terms, but a catalog entry is **not** proof that the corresponding ministry textbook has been imported.

## Add an authorized textbook

1. Put the PDF in `data/curriculum/inbox/`.
2. Copy `data/curriculum/manifest.example.json` to `data/curriculum/manifest.json`.
3. Set the correct grade, subject, term, title, and source URL.
4. Set `license_confirmed` to `true` only after confirming that you are allowed to download, store, extract, and use that file in this service. Do not assume that a public download link grants redistribution rights.
5. Install requirements and run:

   ```bash
   python index_curriculum.py
   ```

The index stores text chunks with grade, subject, term, book title, source URL, page number, and file hash. Classroom retrieval filters by grade, subject, and term and returns the closest normalized Arabic keyword matches (with a fallback to local `data/data/texts/` Arabic files when available).

## Current limitations

- No official ministry PDF textbooks are included in this repository.
- No background scheduler or automatic ministry-library synchronization is implemented.
- Retrieval is normalized keyword matching, not vector search.
- Until an approved textbook is indexed for a grade/subject/term, exam questions and teacher explanations are clearly labeled as general practice (`تدريب عام`).
