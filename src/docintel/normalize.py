"""Parsing and normalising amounts, dates and text."""

from __future__ import annotations

import re
from datetime import date
from difflib import SequenceMatcher

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
AMOUNT_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:[,\s]\d{3})*(?:[.,]\d{2})|\d+[.,]\d{2})(?![\d])")


def parse_amount(value) -> float | None:
    """'1,234.50' / '1.234,50' / 'RM 9.00' / 9 -> float."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    s = re.sub(r"[^\d,.\-]", "", str(value))
    if not s or not re.search(r"\d", s):
        return None
    if "," in s and "." in s:
        s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = f"{head.replace(',', '')}.{tail}" if len(tail) == 2 else s.replace(",", "")
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def amounts_in(text: str) -> list[float]:
    return [a for a in (parse_amount(m) for m in AMOUNT_RE.findall(text)) if a is not None]


def _year(y: str) -> int:
    n = int(y)
    return n + 2000 if n < 100 else n


def parse_date(value) -> str | None:
    """Return an ISO date for the common printed formats (day first, as in Europe and Malaysia)."""
    if not value:
        return None
    s = str(value).strip().lower()
    for pat, order in [
        (r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", "ymd"),
        (r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})", "dmy"),
        (r"(\d{1,2})[\s\-/.]*([a-z]{3})[a-z]*[\s\-/.,]*(\d{2,4})", "dMy"),
        (r"([a-z]{3})[a-z]*[\s\-/.]*(\d{1,2})[\s,]+(\d{4})", "Mdy"),
    ]:
        m = re.search(pat, s)
        if not m:
            continue
        try:
            a, b, c = m.groups()
            if order == "ymd":
                y, mo, d = int(a), int(b), int(c)
            elif order == "dmy":
                d, mo, y = int(a), int(b), _year(c)
                if mo > 12 and d <= 12:
                    d, mo = mo, d
            elif order == "dMy":
                d, mo, y = int(a), MONTHS.get(b[:3]), _year(c)
            else:
                mo, d, y = MONTHS.get(a[:3]), int(b), int(c)
            if not mo:
                continue
            return date(y, mo, d).isoformat()
        except (ValueError, TypeError):
            continue
    return None


def norm_text(s: str | None) -> str:
    """Uppercase, single spaces, no trailing punctuation: the comparison used for names and addresses."""
    if not s:
        return ""
    s = re.sub(r"\s+", " ", str(s).upper()).strip()
    return s.strip(" .,;:")


def similarity(a: str | None, b: str | None) -> float:
    a, b = norm_text(a), norm_text(b)
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()
