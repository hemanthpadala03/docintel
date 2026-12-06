"""Download SROIE (receipts with labelled fields) from GitHub, pick a fixed subset of 100 and OCR it.

Writes eval/cache/labels.json, eval/cache/ocr_tesseract/*.json and eval/cache/ocr_reference/*.json.
Needs git and tesseract. Run: python eval/prepare_sroie.py
"""

from __future__ import annotations

import subprocess
import time

from common import CACHE, SROIE_DIR, load_json, save_json, subset_ids
from PIL import Image

from docintel.ocr import ocr_file, ocr_from_boxes

REPO = "https://github.com/zzzDavid/ICDAR-2019-SROIE.git"


def ensure_dataset() -> None:
    if (SROIE_DIR / "data" / "key").exists():
        return
    SROIE_DIR.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse", REPO, str(SROIE_DIR)], check=True)
    subprocess.run(["git", "-C", str(SROIE_DIR), "sparse-checkout", "set", "data"], check=True)


def reference_boxes(path) -> list:
    rows = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.split(",", 8)
        if len(parts) == 9:
            xs, ys = list(map(int, parts[0:8:2])), list(map(int, parts[1:8:2]))
            rows.append(((min(xs), min(ys), max(xs), max(ys)), parts[8]))
    return rows


def main() -> None:
    ensure_dataset()
    data = SROIE_DIR / "data"
    ids = subset_ids([p.stem for p in (data / "key").glob("*.json")])
    labels, times = {}, []
    for n, doc_id in enumerate(ids, 1):
        img = data / "img" / f"{doc_id}.jpg"
        labels[doc_id] = load_json(data / "key" / f"{doc_id}.json")
        out = CACHE / "ocr_tesseract" / f"{doc_id}.json"
        if not out.exists():
            t0 = time.perf_counter()
            result, _ = ocr_file(img)
            times.append(time.perf_counter() - t0)
            save_json(out, result.to_dict())
        ref = CACHE / "ocr_reference" / f"{doc_id}.json"
        if not ref.exists():
            size = Image.open(img).size
            save_json(ref, ocr_from_boxes(reference_boxes(data / "box" / f"{doc_id}.csv"), size).to_dict())
        if n % 20 == 0:
            print(f"{n}/{len(ids)}")
    save_json(CACHE / "labels.json", labels)
    if times:
        save_json(CACHE / "ocr_timing.json", {"docs": len(times), "mean_seconds": sum(times) / len(times)})
    print("done:", len(ids), "receipts")


if __name__ == "__main__":
    main()
