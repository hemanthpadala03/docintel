"""Rule-based baseline extractor: regular expressions and layout heuristics, no model.

It is the yardstick the LLM extractor is measured against.
"""

from __future__ import annotations

import re

from docintel.normalize import amounts_in, parse_date
from docintel.ocr import OcrResult
from docintel.schema import Extraction

COMPANY_HINTS = re.compile(r"\b(SDN\.?\s*BHD|BHD|ENTERPRISE|TRADING|GMBH|LTD|LIMITED|INC|CO\.|STORE|MART|RESTAURANT|"
                           r"HARDWARE|SUPERMARKET|BOOK|CAFE|MARKETING|SERVICES)\b", re.I)
POSTCODE = re.compile(r"\b\d{5}\b")
TOTAL_RE = re.compile(r"\b(GRAND\s*TOTAL|TOTAL|AMOUNT\s*DUE|NETT?\s*TOTAL|BALANCE\s*DUE|GESAMT|SUMME)\b", re.I)
NOT_TOTAL = re.compile(r"\b(SUB\s*-?\s*TOTAL|TOTAL\s*(QTY|QUANTITY|ITEMS?|DISCOUNT|TAX|GST|SAVINGS)|"
                       r"TOTAL\s*SALES?\s*\(EXCL|EXCLUDING)\b", re.I)
DOCNO_RE = re.compile(r"\b(?:INVOICE|RECEIPT|DOCUMENT|BILL|INV|DOC)\b\.?\s*(?:NO|NUMBER|#)?\.?\s*[:#]?\s*"
                      r"([A-Z0-9][A-Z0-9\-/]{3,})", re.I)


def extract(ocr: OcrResult) -> Extraction:
    lines = [ln.text.strip() for ln in ocr.lines]
    ev: dict[str, list[int]] = {}
    out = Extraction()

    # vendor: first line that looks like a company name, else the first substantial line
    head = list(enumerate(lines[:12]))
    vendor_idx = next((i for i, t in head if COMPANY_HINTS.search(t) and len(t) > 4), None)
    if vendor_idx is None:
        vendor_idx = next((i for i, t in head if sum(c.isalpha() for c in t) >= 5), None)
    if vendor_idx is not None:
        out.vendor_name = lines[vendor_idx]
        ev["vendor_name"] = [vendor_idx]
        # address: following lines up to and including the one with a postcode (max 5 lines)
        addr, ids = [], []
        for j in range(vendor_idx + 1, min(vendor_idx + 7, len(lines))):
            t = lines[j]
            if re.search(r"(GST|REG|TEL|FAX|PHONE|INVOICE|RECEIPT|DATE)", t, re.I) or re.fullmatch(r"[\d\-\sW()]+", t):
                if addr:
                    break
                continue
            addr.append(t)
            ids.append(j)
            if POSTCODE.search(t) and j + 1 < len(lines) and len(lines[j + 1]) > 15:
                continue
            if POSTCODE.search(t):
                if j + 1 < len(lines) and re.fullmatch(r"[A-Z .]{3,20}", lines[j + 1]):
                    addr.append(lines[j + 1])
                    ids.append(j + 1)
                break
        if addr:
            out.vendor_address = " ".join(addr)
            ev["vendor_address"] = ids

    # date: first parsable date in the document
    for i, t in enumerate(lines):
        iso = parse_date(t)
        if iso:
            out.date, ev["date"] = iso, [i]
            break

    # document number
    for i, t in enumerate(lines):
        m = DOCNO_RE.search(t)
        if m:
            out.document_number, ev["document_number"] = m.group(1), [i]
            break

    # total: amounts on lines that say TOTAL (not subtotal etc.), or the line after; take the largest
    candidates: list[tuple[float, int]] = []
    for i, t in enumerate(lines):
        if TOTAL_RE.search(t) and not NOT_TOTAL.search(t):
            found = amounts_in(t) or (amounts_in(lines[i + 1]) if i + 1 < len(lines) else [])
            candidates += [(a, i) for a in found]
    if not candidates:
        candidates = [(a, i) for i, t in enumerate(lines) for a in amounts_in(t)]
    if candidates:
        amount, idx = max(candidates)
        out.total, ev["total"] = amount, [idx]
    out.evidence = ev
    return out
