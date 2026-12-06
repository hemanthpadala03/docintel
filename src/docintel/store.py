"""Per-workspace document storage on disk (a mounted Cloud Storage bucket in production)."""

from __future__ import annotations

import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from docintel.config import get_settings
from docintel.ocr import OcrResult
from docintel.qa.store import Collection, Doc
from docintel.schema import Extraction

_WS = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def normalize_workspace(ws: str | None) -> str:
    return ws if ws and _WS.match(ws) else "default"


class DocumentStore:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _dir(self, doc_id: str) -> Path:
        if not re.fullmatch(r"[a-z0-9]{6,32}", doc_id):
            raise KeyError(doc_id)
        return self.root / doc_id

    def new_id(self) -> str:
        return uuid.uuid4().hex[:12]

    def save(self, doc_id: str, record: dict, page_images=None) -> dict:
        d = self._dir(doc_id)
        d.mkdir(parents=True, exist_ok=True)
        record.setdefault("id", doc_id)
        record.setdefault("created_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
        for i, image in enumerate(page_images or []):
            image.convert("RGB").save(d / f"page{i}.png", optimize=True)
        (d / "doc.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        return record

    def get(self, doc_id: str) -> dict:
        path = self._dir(doc_id) / "doc.json"
        if not path.exists():
            raise KeyError(doc_id)
        return json.loads(path.read_text(encoding="utf-8"))

    def page_path(self, doc_id: str, page: int) -> Path:
        path = self._dir(doc_id) / f"page{int(page)}.png"
        if not path.exists():
            raise KeyError(doc_id)
        return path

    def list(self) -> list[dict]:
        out = []
        for p in self.root.glob("*/doc.json"):
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
        return sorted(out, key=lambda r: r.get("created_at", ""), reverse=True)

    def delete(self, doc_id: str) -> None:
        shutil.rmtree(self._dir(doc_id), ignore_errors=True)

    def collection(self) -> Collection:
        docs = [Doc(r["id"], r.get("file_name", r["id"]), OcrResult.from_dict(r["ocr"]),
                    Extraction(**r["result"]["fields"])) for r in self.list()]
        return Collection(docs)


@lru_cache(maxsize=256)
def get_store(workspace: str = "default") -> DocumentStore:
    root = get_settings().data_dir / "workspaces" / normalize_workspace(workspace)
    return DocumentStore(root)
