"""Loads and indexes the 6 supplied PDFs for retrieval.

The corpus is tiny (6 short documents), so a full vector-DB dependency
would be overkill for this assessment. Instead we chunk each document by
heading/section, build a manual TF-IDF representation over the chunks, and
rank with cosine similarity — all in-memory, no external services, fast to
deploy. See the architecture note for the trade-off.

Each chunk carries metadata the agent's system prompt relies on for source
precedence: status (CURRENT/DEPRECATED), doc_type, and — for contracts —
the account_id they apply to, so retrieval can be scoped to the caller's
own account plus the general policy/SOP docs.
"""
from __future__ import annotations

import math
import os
import re
from collections import Counter
from dataclasses import dataclass

from pypdf import PdfReader

from app.config import DATA_DIR

_STOPWORDS = {
    "the", "a", "an", "of", "to", "and", "or", "in", "on", "for", "is", "are", "be",
    "this", "that", "with", "as", "by", "at", "from", "may", "will", "if", "it", "its",
    "not", "no", "any", "than", "or", "which", "when", "than", "should", "must",
}


@dataclass
class DocChunk:
    chunk_id: str
    source_file: str
    doc_title: str
    status: str  # CURRENT | DEPRECATED
    doc_type: str  # support_policy | sop | product_ops | contract
    account_id: str | None  # set only for contract docs
    heading: str
    text: str


_DOC_META = {
    "01_Support_Policy_v3_CURRENT.pdf": dict(
        doc_title="ParcelPilot Support Policy v3", status="CURRENT",
        doc_type="support_policy", account_id=None,
    ),
    "02_Support_Policy_v2_DEPRECATED.pdf": dict(
        doc_title="ParcelPilot Support Policy v2", status="DEPRECATED",
        doc_type="support_policy", account_id=None,
    ),
    "03_Cancellation_and_Service_Credit_SOP_v4.pdf": dict(
        doc_title="ParcelPilot Cancellation & Service Credit SOP v4", status="CURRENT",
        doc_type="sop", account_id=None,
    ),
    "04_Product_Operations_Guide_and_Known_Issues.pdf": dict(
        doc_title="ParcelPilot Product Operations Guide", status="CURRENT",
        doc_type="product_ops", account_id=None,
    ),
    "05_Northstar_Logistics_Enterprise_Agreement.pdf": dict(
        doc_title="ParcelPilot - Northstar Logistics Enterprise Agreement", status="CURRENT",
        doc_type="contract", account_id="ACCT-001",
    ),
    "06_LumenWorks_Service_Agreement.pdf": dict(
        doc_title="ParcelPilot - LumenWorks Service Agreement", status="CURRENT",
        doc_type="contract", account_id="ACCT-002",
    ),
}

_HEADING_RE = re.compile(r"^\d+\.\s+.+$")


def _extract_text(path: str) -> str:
    reader = PdfReader(path)
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _split_into_sections(text: str) -> list[tuple[str, str]]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    sections: list[tuple[str, list[str]]] = []
    current_heading = "Overview"
    current_body: list[str] = []
    for line in lines:
        if _HEADING_RE.match(line):
            if current_body:
                sections.append((current_heading, current_body))
            current_heading = line
            current_body = []
        else:
            current_body.append(line)
    if current_body:
        sections.append((current_heading, current_body))
    return [(h, " ".join(b)) for h, b in sections]


def _tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9']+", text.lower())
    return [w for w in words if w not in _STOPWORDS and len(w) > 1]


def _load_chunks() -> list[DocChunk]:
    chunks: list[DocChunk] = []
    for filename, meta in _DOC_META.items():
        path = os.path.join(DATA_DIR, filename)
        text = _extract_text(path)
        sections = _split_into_sections(text) or [("Full document", text)]
        for i, (heading, body) in enumerate(sections):
            chunks.append(DocChunk(
                chunk_id=f"{filename}#{i}",
                source_file=filename,
                doc_title=meta["doc_title"],
                status=meta["status"],
                doc_type=meta["doc_type"],
                account_id=meta["account_id"],
                heading=heading,
                text=body,
            ))
    return chunks


class _TfidfIndex:
    def __init__(self, chunks: list[DocChunk]):
        self.chunks = chunks
        self._doc_tokens = [Counter(_tokenize(c.heading + " " + c.text)) for c in chunks]
        n_docs = len(chunks)
        df: Counter = Counter()
        for tokens in self._doc_tokens:
            for term in tokens:
                df[term] += 1
        self._idf = {term: math.log((1 + n_docs) / (1 + count)) + 1 for term, count in df.items()}
        self._doc_vectors = [self._vectorize(tokens) for tokens in self._doc_tokens]
        self._doc_norms = [math.sqrt(sum(v * v for v in vec.values())) or 1.0 for vec in self._doc_vectors]

    def _vectorize(self, tokens: Counter) -> dict[str, float]:
        return {term: freq * self._idf.get(term, 0.0) for term, freq in tokens.items()}

    def search(self, query: str, top_k: int = 5,
               allowed_account_ids: set[str] | None = None,
               exclude_deprecated: bool = True) -> list[tuple[DocChunk, float]]:
        q_tokens = Counter(_tokenize(query))
        q_vec = self._vectorize(q_tokens)
        q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

        scored: list[tuple[DocChunk, float]] = []
        for chunk, doc_vec, doc_norm in zip(self.chunks, self._doc_vectors, self._doc_norms):
            if exclude_deprecated and chunk.status == "DEPRECATED":
                continue
            if chunk.doc_type == "contract" and allowed_account_ids is not None:
                if chunk.account_id not in allowed_account_ids:
                    continue
            dot = sum(w * doc_vec.get(term, 0.0) for term, w in q_vec.items())
            score = dot / (q_norm * doc_norm)
            if score > 0:
                scored.append((chunk, score))
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:top_k]


_CHUNKS = _load_chunks()
_INDEX = _TfidfIndex(_CHUNKS)


def search_documents(query: str, allowed_account_ids: set[str] | None = None, top_k: int = 5) -> list[dict]:
    """Retrieval tool entry point. Deprecated content is excluded from
    normal search results by default (see search_deprecated_for_context for
    the one legitimate exception: explaining why an old answer was wrong)."""
    results = _INDEX.search(query, top_k=top_k, allowed_account_ids=allowed_account_ids, exclude_deprecated=True)
    return [_chunk_to_dict(c, score) for c, score in results]


def search_including_deprecated(query: str, allowed_account_ids: set[str] | None = None, top_k: int = 5) -> list[dict]:
    results = _INDEX.search(query, top_k=top_k, allowed_account_ids=allowed_account_ids, exclude_deprecated=False)
    return [_chunk_to_dict(c, score) for c, score in results]


def _chunk_to_dict(chunk: DocChunk, score: float) -> dict:
    return {
        "source_file": chunk.source_file,
        "doc_title": chunk.doc_title,
        "status": chunk.status,
        "doc_type": chunk.doc_type,
        "account_id": chunk.account_id,
        "heading": chunk.heading,
        "text": chunk.text,
        "relevance": round(float(score), 4),
    }
