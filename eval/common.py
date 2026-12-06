"""Shared paths, dataset subset and scoring for the evaluation."""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from docintel.normalize import norm_text, parse_amount, parse_date, similarity  # noqa: E402

EVAL = ROOT / "eval"
CACHE = EVAL / "cache"          # derived data (OCR output, labels): not committed
RESULTS = EVAL / "results"      # per-document results: committed
SROIE_DIR = Path(__import__("os").environ.get("SROIE_DIR", CACHE / "sroie"))
N_DOCS = 100
SEED = 7

SROIE_FIELDS = {"company": "vendor_name", "address": "vendor_address", "date": "date", "total": "total"}


def subset_ids(all_ids: list[str]) -> list[str]:
    return sorted(random.Random(SEED).sample(sorted(all_ids), N_DOCS))


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


def score_field(name: str, gold, pred) -> tuple[bool, float]:
    """(exact match, soft score) for one SROIE field."""
    if name == "total":
        g, p = parse_amount(gold), parse_amount(pred)
        ok = g is not None and p is not None and abs(g - p) < 0.005
        return ok, 1.0 if ok else 0.0
    if name == "date":
        g, p = parse_date(gold), parse_date(pred)
        ok = g is not None and g == p
        return ok, 1.0 if ok else 0.0
    ok = norm_text(gold) == norm_text(pred)
    return ok, similarity(gold, pred)
