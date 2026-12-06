"""Build gold questions over the 100 receipts from the dataset labels (not from our extraction).

Lookups (one document) and aggregates (sums, counts, max across many documents).
Writes eval/cache/questions.json.
"""

from __future__ import annotations

import random
from collections import defaultdict

from common import CACHE, load_json, save_json

from docintel.normalize import norm_text, parse_amount, parse_date


def main() -> None:
    labels = load_json(CACHE / "labels.json")
    rows = []
    for doc_id, lab in labels.items():
        d, t = parse_date(lab.get("date")), parse_amount(lab.get("total"))
        if d and t is not None and lab.get("company"):
            rows.append({"id": doc_id, "company": lab["company"].strip(), "date": d, "total": t})
    rng = random.Random(11)
    qs: list[dict] = []
    by_company = defaultdict(list)
    for r in rows:
        by_company[norm_text(r["company"])].append(r)
    unique = [v[0] for v in by_company.values() if len(v) == 1]
    for r in rng.sample(unique, 6):
        qs.append({"type": "lookup", "q": f"What was the total on the receipt from {r['company'].title()}?",
                   "gold": r["total"], "kind": "number"})
    for r in rng.sample(unique, 4):
        qs.append({"type": "lookup", "q": f"On what date was the receipt from {r['company'].title()} issued?",
                   "gold": r["date"], "kind": "date"})
    repeated = [v for v in by_company.values() if len(v) >= 2]
    for v in rng.sample(repeated, min(4, len(repeated))):
        name = v[0]["company"].title()
        qs.append({"type": "aggregate", "q": f"How many receipts do I have from {name}?", "gold": len(v),
                   "kind": "number"})
        qs.append({"type": "aggregate", "q": f"How much did I spend in total at {name} across all receipts?",
                   "gold": round(sum(x["total"] for x in v), 2), "kind": "number"})
    by_month = defaultdict(list)
    for r in rows:
        by_month[r["date"][:7]].append(r)
    for month in rng.sample([m for m, v in by_month.items() if len(v) >= 3], 3):
        v = by_month[month]
        label = f"{month[5:]}/{month[:4]}"
        qs.append({"type": "aggregate", "q": f"How many receipts are dated in month {label} (MM/YYYY)?",
                   "gold": len(v), "kind": "number"})
        qs.append({"type": "aggregate", "q": f"What is the sum of all receipt totals dated in month {label} (MM/YYYY)?",
                   "gold": round(sum(x["total"] for x in v), 2), "kind": "number"})
    top = max(rows, key=lambda r: r["total"])
    qs.append({"type": "aggregate", "q": "What is the highest receipt total across all my receipts?",
               "gold": top["total"], "kind": "number"})
    qs.append({"type": "aggregate", "q": "How many receipts have a total above 100?",
               "gold": sum(r["total"] > 100 for r in rows), "kind": "number"})
    years = defaultdict(list)
    for r in rows:
        years[r["date"][:4]].append(r)
    y = max(years, key=lambda k: len(years[k]))
    qs.append({"type": "aggregate", "q": f"How many receipts are from the year {y}?", "gold": len(years[y]),
               "kind": "number"})
    for i, q in enumerate(qs):
        q["id"] = f"q{i + 1:02d}"
    save_json(CACHE / "questions.json", qs)
    print(len(qs), "questions:", sum(q["type"] == "lookup" for q in qs), "lookup,",
          sum(q["type"] == "aggregate" for q in qs), "aggregate")


if __name__ == "__main__":
    main()
