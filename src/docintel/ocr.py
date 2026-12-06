"""Turn a PDF or image into text lines with bounding boxes.

Two engines:
- the PDF's own text layer, for digital PDFs (exact text, no recognition errors);
- Tesseract, for scans and photos (and PDF pages without a text layer).

Every line keeps its page and box, so extracted fields can point at the exact
place in the document they came from.
"""

from __future__ import annotations

import csv
import io
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PIL import Image, ImageOps

from docintel.config import get_settings

RENDER_DPI = 200


@dataclass
class Line:
    id: int
    text: str
    page: int
    bbox: tuple[float, float, float, float]  # x0, y0, x1, y1 in page-image pixels
    conf: float = 1.0


@dataclass
class OcrResult:
    lines: list[Line]
    pages: list[tuple[int, int]]  # (width, height) of each page image
    engine: str
    seconds: float = 0.0
    meta: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)

    def numbered_text(self) -> str:
        """Lines prefixed with their id, e.g. "[L7] Total : 9.00" (used in prompts)."""
        return "\n".join(f"[L{line.id}] {line.text}" for line in self.lines)

    def to_dict(self) -> dict:
        return {"engine": self.engine, "seconds": round(self.seconds, 3), "pages": self.pages,
                "lines": [asdict(line) for line in self.lines], "meta": self.meta}

    @classmethod
    def from_dict(cls, d: dict) -> OcrResult:
        lines = [Line(id=x["id"], text=x["text"], page=x["page"], bbox=tuple(x["bbox"]), conf=x.get("conf", 1.0))
                 for x in d["lines"]]
        return cls(lines=lines, pages=[tuple(p) for p in d["pages"]], engine=d["engine"],
                   seconds=d.get("seconds", 0.0), meta=d.get("meta", {}))


def _sort_and_number(lines: list[Line]) -> list[Line]:
    lines.sort(key=lambda ln: (ln.page, round(ln.bbox[1] / 8), ln.bbox[0]))
    for i, ln in enumerate(lines):
        ln.id = i
    return lines


def tesseract_lines(image: Image.Image, page: int = 0, psm: int = 4) -> list[Line]:
    """OCR one page image with Tesseract (TSV output) and group words into lines."""
    image = ImageOps.exif_transpose(image).convert("RGB")
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    cmd = [get_settings().tesseract_cmd, "stdin", "stdout", "--psm", str(psm), "-l", "eng", "tsv"]
    proc = subprocess.run(cmd, input=buf.getvalue(), capture_output=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"tesseract failed: {proc.stderr.decode(errors='ignore')[:300]}")
    rows = csv.DictReader(io.StringIO(proc.stdout.decode("utf-8", errors="ignore")), delimiter="\t",
                          quoting=csv.QUOTE_NONE)
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        if r.get("level") != "5" or not (r.get("text") or "").strip():
            continue
        groups.setdefault((r["block_num"], r["par_num"], r["line_num"]), []).append(r)
    lines = []
    for words in groups.values():
        x0 = min(int(w["left"]) for w in words)
        y0 = min(int(w["top"]) for w in words)
        x1 = max(int(w["left"]) + int(w["width"]) for w in words)
        y1 = max(int(w["top"]) + int(w["height"]) for w in words)
        confs = [float(w["conf"]) for w in words if float(w["conf"]) >= 0]
        text = " ".join(w["text"].strip() for w in words)
        lines.append(Line(0, text, page, (x0, y0, x1, y1), round(sum(confs) / len(confs) / 100, 3) if confs else 0.0))
    return lines


def _pdf_text_layer(page, scale: float, page_no: int) -> list[Line]:
    textpage = page.get_textpage()
    height = page.get_height()
    lines = []
    for i in range(textpage.count_rects()):
        left, bottom, right, top = textpage.get_rect(i)
        text = textpage.get_text_bounded(left, bottom, right, top).strip()
        if text:
            lines.append(Line(0, " ".join(text.split()), page_no,
                              (left * scale, (height - top) * scale, right * scale, (height - bottom) * scale)))
    return lines


def ocr_file(path: str | Path, max_pages: int | None = None) -> tuple[OcrResult, list[Image.Image]]:
    """OCR a PDF or image file. Returns the result and the rendered page images."""
    path = Path(path)
    max_pages = max_pages or get_settings().max_pages
    t0 = time.perf_counter()
    lines: list[Line] = []
    images: list[Image.Image] = []
    engines = set()
    if path.suffix.lower() == ".pdf":
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(path))
        scale = RENDER_DPI / 72
        for page_no in range(min(len(pdf), max_pages)):
            page = pdf[page_no]
            image = page.render(scale=scale).to_pil()
            images.append(image)
            layer = _pdf_text_layer(page, scale, page_no)
            if sum(len(ln.text) for ln in layer) >= 40:
                lines.extend(layer)
                engines.add("pdf-text")
            else:
                lines.extend(tesseract_lines(image, page_no))
                engines.add("tesseract")
    else:
        image = Image.open(path)
        image.load()
        images.append(ImageOps.exif_transpose(image).convert("RGB"))
        lines.extend(tesseract_lines(images[0], 0))
        engines.add("tesseract")
    result = OcrResult(_sort_and_number(lines), [im.size for im in images], "+".join(sorted(engines)),
                       time.perf_counter() - t0)
    return result, images


def ocr_from_boxes(rows: list[tuple[tuple[float, float, float, float], str]], size: tuple[int, int]) -> OcrResult:
    """Build an OcrResult from given boxes and text (e.g. a dataset's reference OCR)."""
    lines = [Line(0, text, 0, bbox) for bbox, text in rows if text.strip()]
    return OcrResult(_sort_and_number(lines), [size], "reference")
