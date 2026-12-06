"""One-shot RAG: retrieve the k most relevant documents' text and answer in one LLM call."""

from __future__ import annotations

import time

from docintel.llm import ChatClient, Usage
from docintel.qa.store import Collection

SYSTEM = """You answer questions about a user's receipts and invoices using only the documents provided.
Cite documents as [doc:ID]. If the documents provided are not enough to answer, say so.
End with one line: ANSWER: <the short final answer: a number, date (YYYY-MM-DD) or name>"""


def answer(question: str, col: Collection, client: ChatClient, k: int = 4) -> dict:
    t0 = time.perf_counter()
    docs = col.search(question, k=k)
    context = "\n\n".join(f"[doc:{d.id}] ({d.name})\n{d.ocr.text}" for d in docs)
    msg, usage = client.complete([{"role": "system", "content": SYSTEM},
                                  {"role": "user", "content": f"Documents:\n{context}\n\nQuestion: {question}"}],
                                 max_tokens=600)
    return {"answer": msg.content or "", "mode": "rag", "docs": [d.id for d in docs], "steps": 1,
            "usage": usage.to_dict(), "seconds": round(time.perf_counter() - t0, 3)}


def total_usage(results: list[dict]) -> Usage:
    u = Usage()
    for r in results:
        d = r["usage"]
        u.add(Usage(d["input_tokens"], d["output_tokens"], d["llm_calls"], d["llm_seconds"], d["models"]))
    return u
