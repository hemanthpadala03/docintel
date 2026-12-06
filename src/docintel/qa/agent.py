"""Tool-calling agent: the model writes SQL over the extracted fields and can search the raw text.

Totals, counts and comparisons across many documents are exact here, where top-k retrieval
only ever sees k documents.
"""

from __future__ import annotations

import json
import re
import time

from docintel.llm import ChatClient, Usage
from docintel.qa.store import Collection

SYSTEM = """You answer questions about a user's receipts and invoices. You have two tools:
- run_sql: read-only DuckDB SQL over two tables
    documents(doc_id, file_name, vendor_name, vendor_address, document_number, date DATE, currency,
              subtotal DOUBLE, tax DOUBLE, total DOUBLE)
    line_items(doc_id, description, quantity, unit_price, amount)
  Vendor names come from OCR, so match them loosely: vendor_name ILIKE '%keyword%'.
- search_text: keyword search over the documents' full text, for anything not in the tables.
Use the tools, check the result, then answer briefly. Cite documents as [doc:ID].
End with one line: ANSWER: <the short final answer: a number, date (YYYY-MM-DD) or name>"""

TOOLS = [
    {"type": "function", "function": {
        "name": "run_sql", "description": "Run one read-only SQL query (SELECT or WITH) and get up to 50 rows.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "search_text", "description": "Keyword search over the documents' OCR text; returns the top matches.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
]

READ_ONLY = re.compile(r"^\s*(select|with)\b", re.I)
FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|create|alter|attach|copy|pragma|install|load|export)\b", re.I)


def run_sql(con, query: str) -> dict:
    if not READ_ONLY.match(query) or FORBIDDEN.search(query):
        return {"error": "only a single read-only SELECT/WITH query is allowed"}
    try:
        cur = con.execute(query)
        cols = [c[0] for c in cur.description]
        rows = cur.fetchmany(50)
        return {"columns": cols, "rows": [[(v.isoformat() if hasattr(v, "isoformat") else v) for v in r]
                                          for r in rows]}
    except Exception as exc:  # noqa: BLE001 - return SQL errors to the model so it can fix the query
        return {"error": str(exc)[:300]}


def answer(question: str, col: Collection, client: ChatClient, max_steps: int = 6) -> dict:
    t0 = time.perf_counter()
    con = col.sql()
    usage = Usage()
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}]
    trace = []
    for step in range(1, max_steps + 1):
        if step == max_steps:
            # Out of steps: ask for the answer. Tools stay declared, because some providers reject a reply
            # that calls a tool which is no longer offered; a tool call here simply ends with no answer.
            messages.append({"role": "user", "content": "Stop using tools now and give the final answer."})
        msg, u = client.complete(messages, tools=TOOLS, max_tokens=700)
        usage.add(u)
        calls = getattr(msg, "tool_calls", None) or []
        if not calls or step == max_steps:
            return {"answer": msg.content or "", "mode": "agent", "steps": step, "trace": trace,
                    "usage": usage.to_dict(), "seconds": round(time.perf_counter() - t0, 3)}
        messages.append({"role": "assistant", "content": msg.content or "",
                         "tool_calls": [{"id": c.id, "type": "function",
                                         "function": {"name": c.function.name, "arguments": c.function.arguments}}
                                        for c in calls]})
        for c in calls:
            try:
                args = json.loads(c.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            if c.function.name == "run_sql":
                result = run_sql(con, str(args.get("query", "")))
            elif c.function.name == "search_text":
                docs = col.search(str(args.get("query", "")), k=3)
                result = {"matches": [{"doc_id": d.id, "text": d.ocr.text[:1500]} for d in docs]}
            else:
                result = {"error": f"unknown tool {c.function.name}"}
            trace.append({"tool": c.function.name, "args": args, "result_preview": json.dumps(result)[:300]})
            messages.append({"role": "tool", "tool_call_id": c.id, "content": json.dumps(result)[:6000]})
    return {"answer": "", "mode": "agent", "steps": max_steps, "trace": trace, "usage": usage.to_dict(),
            "seconds": round(time.perf_counter() - t0, 3)}
