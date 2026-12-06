"""Extraction pipeline: OCR result -> fields, validation report, cost and timing."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from docintel.extract import llm_extract, rules
from docintel.llm import ChatClient, Usage
from docintel.ocr import OcrResult
from docintel.schema import Extraction
from docintel.validate import Report, validate

MODES = ("rules", "llm", "llm+validate")


@dataclass
class Result:
    extraction: Extraction
    report: Report
    mode: str
    usage: Usage = field(default_factory=Usage)
    seconds: float = 0.0
    repaired: bool = False

    def to_dict(self) -> dict:
        return {"fields": self.extraction.model_dump(), "validation": self.report.to_dict(), "mode": self.mode,
                "usage": self.usage.to_dict(), "seconds": round(self.seconds, 3), "repaired": self.repaired}


def run(ocr: OcrResult, mode: str = "llm+validate", client: ChatClient | None = None) -> Result:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    t0 = time.perf_counter()
    usage = Usage()
    repaired = False
    if mode == "rules":
        ex = rules.extract(ocr)
        report = validate(ex, ocr)
    else:
        client = client or ChatClient()
        ex, u, messages = llm_extract.extract(ocr, client)
        usage.add(u)
        report = validate(ex, ocr)
        if mode == "llm+validate" and report.errors:
            fixed, u2 = llm_extract.repair(messages, [str(i) for i in report.errors], client)
            usage.add(u2)
            fixed_report = validate(fixed, ocr)
            if len(fixed_report.errors) <= len(report.errors):
                ex, report, repaired = fixed, fixed_report, True
    return Result(ex, report, mode, usage, time.perf_counter() - t0, repaired)
