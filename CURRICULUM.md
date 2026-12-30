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

The index stores text chunks with grade, subject, term, book title, source URL, page number, and file hash. Classroom retrieval filters by grade, subject, and term and returns the closest normalized Arabic keyword matches. There is no fallback to bundled text files.

## Current limitations

- No official ministry PDF textbooks or bundled legacy text extracts are included in this repository.
- No background scheduler or automatic ministry-library synchronization is implemented.
- Retrieval is normalized keyword matching, not vector search.
- Until an approved textbook is indexed for a grade/subject/term, exam questions and teacher explanations are generated as general practice (`تدريب عام`). The exam catalog and classroom remain available without any curriculum files.
- Image OCR (`/ocr`) and the OCR/extraction/merge scripts are separate from curriculum retrieval and remain available.
