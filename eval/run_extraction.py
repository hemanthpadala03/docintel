"""Extraction accuracy on the SROIE subset: rules vs LLM vs LLM + validation, on two OCR inputs.

    python eval/run_extraction.py --modes rules llm llm+validate --ocr tesseract reference

Results are cached per document (resumable): eval/results/extraction/<mode>__<ocr>.json
"""

from __future__ import annotations

import argparse
import os
import time

from common import CACHE, RESULTS, SROIE_FIELDS, load_json, save_json, score_field

from docintel.llm import ChatClient, LLMUnavailable
from docintel.ocr import OcrResult
from docintel.pipeline import run


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", nargs="+", default=["rules", "llm", "llm+validate"])
    ap.add_argument("--ocr", nargs="+", default=["tesseract"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--pause", type=float, default=float(os.environ.get("EVAL_PAUSE", "1.0")))
    args = ap.parse_args()
    labels = load_json(CACHE / "labels.json")
    ids = sorted(labels)[: args.limit or None]
    client = None
    for ocr_name in args.ocr:
        for mode in args.modes:
            out_path = RESULTS / "extraction" / f"{mode.replace('+', '_')}__{ocr_name}.json"
            done = load_json(out_path) if out_path.exists() else {}
            if mode != "rules" and client is None:
                client = ChatClient()
            for n, doc_id in enumerate(ids, 1):
                if doc_id in done:
                    continue
                ocr = OcrResult.from_dict(load_json(CACHE / f"ocr_{ocr_name}" / f"{doc_id}.json"))
                try:
                    res = run(ocr, mode, client)
                except LLMUnavailable as exc:
                    print(f"  {doc_id}: {exc}; stopping (results so far are saved)")
                    save_json(out_path, done)
                    return
                except Exception as exc:  # noqa: BLE001 - one bad document must not stop the run
                    # Counted as a failure: every field scores 0, so the accuracy stays honest.
                    print(f"  {doc_id}: failed ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
                    done[doc_id] = {"fields": {}, "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                                    "validation": {"issues": [], "status": {}}, "repaired": False, "seconds": 0.0,
                                    "usage": {"input_tokens": 0, "output_tokens": 0, "llm_calls": 0},
                                    "score": {f: {"exact": False, "soft": 0.0} for f in SROIE_FIELDS}}
                    continue
                rec = res.to_dict()
                rec["score"] = {}
                for gold_name, field in SROIE_FIELDS.items():
                    exact, soft = score_field(gold_name, labels[doc_id].get(gold_name), rec["fields"].get(field))
                    rec["score"][gold_name] = {"exact": exact, "soft": round(soft, 3)}
                done[doc_id] = rec
                if n % 10 == 0:
                    save_json(out_path, done)
                    print(f"  {mode} / {ocr_name}: {n}/{len(ids)}", flush=True)
                if mode != "rules" and args.pause:
                    time.sleep(args.pause)
            save_json(out_path, done)
            acc = {f: sum(r["score"][f]["exact"] for r in done.values()) / len(done) for f in SROIE_FIELDS}
            print(f"{mode:13s} {ocr_name:10s} " + "  ".join(f"{f} {v:.0%}" for f, v in acc.items()))


if __name__ == "__main__":
    main()
