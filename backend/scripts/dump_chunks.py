"""Dumps every chunk produced by app.documents' PDF-chunking pipeline into
its own text file, for inspection/debugging — one file per chunk, with a
small metadata header. Re-run this any time the source PDFs or the chunking
logic in app/documents.py change, so the committed dump stays in sync.

Usage (from backend/):
    python scripts/dump_chunks.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.documents import _CHUNKS  # noqa: E402

OUT_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "docs", "chunks",
)


def main() -> None:
    os.makedirs(OUT_DIR, exk.chunk_id}\n"
            f"source_file: {chunk.source_file}\n"
            f"doc_title: {chunk.doc_title}\n"
            f"status: {chunk.status}\n"
            f"doc_type: {chunk.doc_type}\n"
            f"account_id: {chunk.accoist_ok=True)
    for old in os.listdir(OUT_DIR):
        if old.endswith(".txt"):
            os.remove(os.path.join(OUT_DIR, old))

    for idx, chunk in enumerate(_CHUNKS):
        chunk_num = chunk.chunk_id.split("#")[-1]
        stem = chunk.source_file.replace(".pdf", "")
        filename = f"{idx:02d}_{stem}_chunk{chunk_num}.txt"
        content = (
            f"chunk_id: {chununt_id}\n"
            f"heading: {chunk.heading}\n"
            f"char_count: {len(chunk.text)}\n"
            f"---\n"
            f"{chunk.text}\n"
        )
        with open(os.path.join(OUT_DIR, filename), "w", encoding="utf-8") as f:
            f.write(content)

    print(f"Wrote {len(_CHUNKS)} chunk files to {OUT_DIR}")


if __name__ == "__main__":
    main()
