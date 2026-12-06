"""Question answering over the 100 extracted receipts: one-shot RAG vs SQL agent.

Uses the llm+validate extraction on Tesseract OCR (what the app would have), and gold answers
computed from the dataset labels. Resumable: eval/results/qa/<mode>.json
"""

from __future__ import annotations

import argparse
import os
import re
import time

from common import CACHE, RESULTS, load_json, save_json

from docintel.llm import ChatClient, LLMUnavailable
from docintel.normalize import parse_date
from docintel.ocr import OcrResult
from docintel.qa import agent, rag
from docintel.qa.store import Collection, Doc
from docintel.schema import Extraction


def final_answer(text: str) -> str:
    m = re.findall(r"ANSWER:\s*(.+)", text or "")
    if m:
        return m[-1].strip()
    lines = (text or "").strip().splitlines()
    return lines[-1].strip() if lines else ""


def correct(q: dict, answer_text: str) -> bool:
    ans = final_answer(answer_text)
    if q["kind"] == "date":
        return parse_date(ans) == q["gold"]
    nums = [float(x.replace(",", "")) for x in re.findall(r"-?\d[\d,]*\.?\d*", ans)]
    return any(abs(n - float(q["gold"])) < 0.011 for n in nums)


def build_collection(extraction_file: str = "llm_validate__tesseract.json") -> Collection:
    ex = load_json(RESULTS / "extraction" / extraction_file)
    docs = []
    for doc_id, rec in sorted(ex.items()):
        ocr = OcrResult.from_dict(load_json(CACHE / "ocr_tesseract" / f"{doc_id}.json"))
        docs.append(Doc(doc_id, f"receipt_{doc_id}.jpg", ocr, Extraction(**rec["fields"])))
    return Collection(docs)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", nargs="+", default=["rag", "agent"])
    ap.add_argument("--pause", type=float, default=float(os.environ.get("EVAL_PAUSE", "2.0")))
    args = ap.parse_args()
    questions = load_json(CACHE / "questions.json")
    col = build_collection()
    client = ChatClient()
    for mode in args.modes:
        out_path = RESULTS / "qa" / f"{mode}.json"
        done = load_json(out_path) if out_path.exists() else {}
        fn = rag.answer if mode == "rag" else agent.answer
        for q in questions:
            if q["id"] in done:
                continue
            try:
                res = fn(q["q"], col, client)
            except LLMUnavailable as exc:
                print(f"  {q['id']}: {exc}; stopping (results so far are saved)")
                save_json(out_path, done)
                return
            except Exception as exc:  # noqa: BLE001 - one bad question must not stop the run; counted wrong
                print(f"  {q['id']}: failed ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
                res = {"answer": "", "error": f"{type(exc).__name__}: {str(exc)[:300]}", "seconds": 0.0,
                       "usage": {"input_tokens": 0, "output_tokens": 0, "llm_calls": 0}}
            res.update({"question": q["q"], "type": q["type"], "gold": q["gold"],
                        "final": final_answer(res["answer"]), "correct": correct(q, res["answer"])})
            done[q["id"]] = res
            save_json(out_path, done)
            print(f"  {mode} {q['id']} {'ok ' if res['correct'] else 'ERR'} gold={q['gold']} got={res['final'][:60]}",
                  flush=True)
            time.sleep(args.pause)
        for t in ("lookup", "aggregate"):
            rs = [r for r in done.values() if r["type"] == t]
            if rs:
                print(f"{mode:6s} {t:9s} {sum(r['correct'] for r in rs)}/{len(rs)}")


if __name__ == "__main__":
    main()
