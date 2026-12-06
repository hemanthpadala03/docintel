"""LLM extraction: OCR lines in, schema-validated JSON out, with the line ids each field came from."""

from __future__ import annotations

import json

from docintel.llm import ChatClient, Usage
from docintel.normalize import parse_amount, parse_date
from docintel.ocr import OcrResult
from docintel.schema import Extraction, LineItem

SYSTEM = """You extract structured data from the OCR text of one receipt or invoice.
Each OCR line starts with its id, like [L7]. Return one JSON object with exactly these keys:
{"vendor_name": str|null, "vendor_address": str|null, "document_number": str|null,
 "date": "YYYY-MM-DD"|null, "currency": str|null, "subtotal": number|null, "tax": number|null,
 "total": number|null,
 "line_items": [{"description": str, "quantity": number|null, "unit_price": number|null, "amount": number|null}],
 "evidence": {"<field name>": [line ids as integers]}}
Rules:
- vendor_name: the seller's company or shop name as printed (not the cashier, not a slogan).
- vendor_address: the seller's full postal address, lines joined with single spaces,
  without phone, fax, email or tax ids.
- Copy names and addresses from the text. Fix only obvious OCR character errors (0/O, 1/I, 5/S) when the word is clear.
- date: the document date, converted to YYYY-MM-DD. Printed dates are day first unless clearly not.
- total: the final amount due including tax (the grand or rounded total). Never cash tendered or change.
- Amounts are plain numbers without currency symbols.
- evidence: for every non-null field, the ids of the lines it was read from.
- Use null when a value is not in the document. Never guess."""


def _messages(ocr: OcrResult) -> list[dict]:
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": "OCR lines:\n" + ocr.numbered_text()}]


def coerce(data: dict) -> Extraction:
    """Turn the model's JSON into an Extraction, normalising amounts and dates defensively."""
    items = []
    for it in data.get("line_items") or []:
        if isinstance(it, dict):
            items.append(LineItem(description=str(it.get("description") or ""),
                                  quantity=parse_amount(it.get("quantity")),
                                  unit_price=parse_amount(it.get("unit_price")),
                                  amount=parse_amount(it.get("amount"))))
    evidence = {}
    for k, v in (data.get("evidence") or {}).items():
        ids = v if isinstance(v, list) else [v]
        clean = []
        for x in ids:
            try:
                clean.append(int(str(x).lstrip("Ll")))
            except ValueError:
                pass
        evidence[k] = clean

    def text(v):
        return " ".join(str(v).split()) if v not in (None, "", "null") else None

    return Extraction(
        vendor_name=text(data.get("vendor_name")), vendor_address=text(data.get("vendor_address")),
        document_number=text(data.get("document_number")),
        date=parse_date(data.get("date")) or (text(data.get("date")) and parse_date(text(data.get("date")))),
        currency=text(data.get("currency")), subtotal=parse_amount(data.get("subtotal")),
        tax=parse_amount(data.get("tax")), total=parse_amount(data.get("total")),
        line_items=items, evidence=evidence)


def extract(ocr: OcrResult, client: ChatClient) -> tuple[Extraction, Usage, list[dict]]:
    messages = _messages(ocr)
    data, usage = client.complete_json(messages)
    messages.append({"role": "assistant", "content": json.dumps(data)})
    return coerce(data), usage, messages


def repair(messages: list[dict], issues: list[str], client: ChatClient) -> tuple[Extraction, Usage]:
    """Send the validation problems back once and ask for a corrected object."""
    note = ("A validator checked your answer against the document and found these problems:\n- "
            + "\n- ".join(issues)
            + "\nRe-read the OCR lines and return the corrected JSON object (same keys). "
              "Keep values that were correct; use null for anything the document does not contain.")
    data, usage = client.complete_json(messages + [{"role": "user", "content": note}])
    return coerce(data), usage
