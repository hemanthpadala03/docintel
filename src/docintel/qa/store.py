"""A collection of processed documents, as text (for retrieval) and as SQL tables (for the agent)."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

import duckdb

from docintel.ocr import OcrResult
from docintel.schema import Extraction


@dataclass
class Doc:
    id: str
    name: str
    ocr: OcrResult
    fields: Extraction


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", text.lower())


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.docs, self.k1, self.b = docs, k1, b
        self.avgdl = sum(map(len, docs)) / max(len(docs), 1)
        df = Counter(t for d in docs for t in set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.tf = [Counter(d) for d in docs]

    def scores(self, query: list[str]) -> list[float]:
        out = []
        for tf, d in zip(self.tf, self.docs, strict=True):
            s = 0.0
            for t in query:
                if t in tf:
                    f = tf[t]
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * len(d) / self.avgdl))
            out.append(s)
        return out


class Collection:
    def __init__(self, docs: list[Doc]):
        self.docs = docs
        self.by_id = {d.id: d for d in docs}
        self._bm25 = BM25([tokenize(d.ocr.text + " " + (d.fields.vendor_name or "")) for d in docs])

    def search(self, query: str, k: int = 4) -> list[Doc]:
        scores = self._bm25.scores(tokenize(query))
        order = sorted(range(len(self.docs)), key=lambda i: -scores[i])
        return [self.docs[i] for i in order[:k] if scores[i] > 0]

    def sql(self) -> duckdb.DuckDBPyConnection:
        """In-memory DuckDB with two tables: documents and line_items."""
        con = duckdb.connect(":memory:")
        con.execute("""CREATE TABLE documents (doc_id VARCHAR, file_name VARCHAR, vendor_name VARCHAR,
            vendor_address VARCHAR, document_number VARCHAR, date DATE, currency VARCHAR,
            subtotal DOUBLE, tax DOUBLE, total DOUBLE)""")
        con.execute("""CREATE TABLE line_items (doc_id VARCHAR, description VARCHAR, quantity DOUBLE,
            unit_price DOUBLE, amount DOUBLE)""")
        for d in self.docs:
            f = d.fields
            con.execute("INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?,?)",
                        [d.id, d.name, f.vendor_name, f.vendor_address, f.document_number, f.date, f.currency,
                         f.subtotal, f.tax, f.total])
            for it in f.line_items:
                con.execute("INSERT INTO line_items VALUES (?,?,?,?,?)",
                            [d.id, it.description, it.quantity, it.unit_price, it.amount])
        return con
