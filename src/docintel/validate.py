"""Check an extraction against the document it came from.

- Grounding: every value must be findable in the OCR lines (with evidence line ids).
- Arithmetic: subtotal + tax = total; line items add up; the total is not smaller than an item.
- Plausibility: dates parse and are not in the future.

The issues drive one automatic repair round and are shown to the user as per-field status.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from docintel.normalize import amounts_in, norm_text, parse_date, similarity
from docintel.ocr import OcrResult
from docintel.schema import AMOUNT_FIELDS, TEXT_FIELDS, Extraction

TOL = 0.051
PAYMENT = re.compile(r"\b(CASH|CHANGE|TENDER(ED)?|CARD|VISA|MASTER|PAID|RECEIVED|BALANCE\s*RETURN|KEMBALI)\b", re.I)
TOTAL_LINE = re.compile(r"\bTOTAL\b", re.I)
NOT_TOTAL = re.compile(r"\b(SUB\s*-?\s*TOTAL|TOTAL\s*(QTY|QUANTITY|ITEMS?|DISCOUNT|SAVINGS)|EXCL)", re.I)


@dataclass
class Issue:
    field: str
    message: str
    severity: str = "error"  # error -> triggers repair; warning -> shown only

    def __str__(self) -> str:
        return f"{self.field}: {self.message}"


@dataclass
class Report:
    issues: list[Issue] = field(default_factory=list)
    status: dict[str, str] = field(default_factory=dict)  # field -> verified | unverified | missing

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    def to_dict(self) -> dict:
        return {"issues": [i.__dict__ for i in self.issues], "status": self.status}


def _best_window(value: str, ocr: OcrResult, max_lines: int = 5) -> tuple[float, list[int]]:
    """Best similarity of value against any run of up to max_lines consecutive OCR lines."""
    best, ids = 0.0, []
    lines = ocr.lines
    for i in range(len(lines)):
        joined = ""
        for j in range(i, min(i + max_lines, len(lines))):
            joined = (joined + " " + lines[j].text).strip()
            s = similarity(value, joined)
            if s > best:
                best, ids = s, list(range(i, j + 1))
    return best, ids


def _amount_lines(value: float, ocr: OcrResult) -> list[int]:
    return [ln.id for ln in ocr.lines if any(abs(a - value) < 0.005 for a in amounts_in(ln.text))]


def validate(ex: Extraction, ocr: OcrResult, today: date | None = None) -> Report:
    rep = Report()
    today = today or date.today()
    by_id = {ln.id: ln for ln in ocr.lines}

    for f in TEXT_FIELDS:
        value = getattr(ex, f)
        if not value:
            rep.status[f] = "missing"
            continue
        cited = [by_id[i].text for i in ex.evidence.get(f, []) if i in by_id]
        score = similarity(value, " ".join(cited)) if cited else 0.0
        if score < 0.75:
            score, ids = _best_window(value, ocr)
            if ids:
                ex.evidence[f] = ids
        if f == "document_number":
            found = norm_text(value).replace(" ", "") in norm_text(ocr.text).replace(" ", "")
            score = 1.0 if found else score
        if score >= 0.75:
            rep.status[f] = "verified"
        else:
            rep.status[f] = "unverified"
            rep.issues.append(Issue(f, f"'{value}' was not found in the document text"))

    if ex.date:
        iso = parse_date(ex.date)
        if not iso:
            rep.issues.append(Issue("date", f"'{ex.date}' is not a valid date"))
            rep.status["date"] = "unverified"
        else:
            printed = [ln.id for ln in ocr.lines if parse_date(ln.text) == iso]
            if date.fromisoformat(iso) > today:
                rep.issues.append(Issue("date", f"{iso} is in the future"))
                rep.status["date"] = "unverified"
            elif printed:
                ex.evidence["date"] = printed[:1]
                rep.status["date"] = "verified"
            else:
                rep.issues.append(Issue("date", f"{iso} does not match any date printed in the document"))
                rep.status["date"] = "unverified"
    else:
        rep.status["date"] = "missing"

    for f in AMOUNT_FIELDS:
        value = getattr(ex, f)
        if value is None:
            rep.status[f] = "missing"
            continue
        where = _amount_lines(value, ocr)
        if where:
            ex.evidence[f] = ex.evidence.get(f) if set(ex.evidence.get(f, [])) & set(where) else where[:1]
            rep.status[f] = "verified"
        else:
            rep.status[f] = "unverified"
            rep.issues.append(Issue(f, f"the amount {value:.2f} does not appear in the document"))

    if ex.total is not None and rep.status.get("total") == "verified":
        where = [by_id[i] for i in _amount_lines(ex.total, ocr)]
        if where and all(PAYMENT.search(ln.text) and not TOTAL_LINE.search(ln.text) for ln in where):
            rep.status["total"] = "unverified"
            rep.issues.append(Issue("total", f"{ex.total:.2f} only appears next to cash/change/payment, "
                                             "not as the document total"))
        else:
            printed = [a for ln in ocr.lines if TOTAL_LINE.search(ln.text) and not NOT_TOTAL.search(ln.text)
                       for a in amounts_in(ln.text)]
            if printed and all(abs(a - ex.total) > TOL for a in printed):
                rep.status["total"] = "unverified"
                shown = ", ".join(f"{a:.2f}" for a in printed[:3])
                rep.issues.append(Issue("total", f"{ex.total:.2f} differs from the amount on the TOTAL line ({shown})"))

    if ex.total is not None and ex.subtotal is not None and ex.tax is not None:
        if abs(ex.subtotal + ex.tax - ex.total) > TOL and abs(ex.subtotal - ex.total) > TOL:
            rep.issues.append(Issue("total", f"subtotal {ex.subtotal:.2f} + tax {ex.tax:.2f} does not give the total "
                                             f"{ex.total:.2f} (and the subtotal is not the total either)"))
            rep.status["total"] = "unverified"
    item_amounts = [it.amount for it in ex.line_items if it.amount is not None]
    if ex.total is not None and item_amounts:
        if max(item_amounts) > ex.total + TOL:
            rep.issues.append(Issue("total", f"total {ex.total:.2f} is smaller than a line item "
                                             f"({max(item_amounts):.2f})"))
        if len(item_amounts) >= 2:
            s = round(sum(item_amounts), 2)
            targets = [v for v in (ex.subtotal, ex.total) if v is not None]
            if targets and all(abs(s - t) > TOL for t in targets):
                rep.issues.append(Issue("line_items", f"line items add up to {s:.2f}, not to the subtotal/total",
                                        "warning"))
    return rep
