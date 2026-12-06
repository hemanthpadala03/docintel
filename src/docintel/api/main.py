"""FastAPI app: upload documents, review extracted fields, ask questions across them."""

from __future__ import annotations

import csv
import io
import json
import tempfile
import time
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from docintel import __version__, pipeline
from docintel.api.ratelimit import client_ip, questions, uploads
from docintel.config import get_settings
from docintel.llm import ChatClient, LLMUnavailable
from docintel.ocr import ocr_file
from docintel.qa import agent, rag
from docintel.schema import FIELDS, Extraction
from docintel.store import DocumentStore, get_store
from docintel.validate import validate

STATIC = Path(__file__).resolve().parents[1] / "web" / "static"
ALLOWED = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}

app = FastAPI(title="docintel", version=__version__)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def _store(x_workspace: str | None = Header(None), ws: str | None = Query(None)) -> DocumentStore:
    return get_store(x_workspace or ws or "default")


def _summary(r: dict) -> dict:
    f = r["result"]["fields"]
    status = r["result"]["validation"]["status"]
    return {"id": r["id"], "file_name": r.get("file_name"), "created_at": r.get("created_at"),
            "vendor_name": f.get("vendor_name"), "date": f.get("date"), "total": f.get("total"),
            "currency": f.get("currency"), "needs_review": any(v == "unverified" for v in status.values()),
            "edited": r.get("edited", False), "engine": r["ocr"]["engine"], "mode": r["result"]["mode"]}


def process(path: Path, file_name: str, store: DocumentStore) -> dict:
    s = get_settings()
    t0 = time.perf_counter()
    ocr, images = ocr_file(path)
    if not ocr.lines:
        raise HTTPException(422, "No text found in this document. Try a sharper scan or photo.")
    mode = "llm+validate" if s.has_llm else "rules"
    try:
        result = pipeline.run(ocr, mode)
    except LLMUnavailable:
        result = pipeline.run(ocr, "rules")
    record = {"file_name": file_name, "ocr": ocr.to_dict(), "result": result.to_dict(),
              "timing": {"ocr_seconds": round(ocr.seconds, 3), "extraction_seconds": round(result.seconds, 3),
                         "total_seconds": round(time.perf_counter() - t0, 3)}}
    return store.save(store.new_id(), record, images)


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (STATIC / "index.html").read_text(encoding="utf-8")


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@app.get("/api/info")
def info() -> dict:
    s = get_settings()
    return {"version": __version__, "llm": s.has_llm, "model": s.llm_model if s.has_llm else None,
            "fallback_model": s.llm_fallback_model if s.has_llm else None, "max_upload_mb": s.max_upload_mb,
            "max_pages": s.max_pages, "fields": FIELDS}


@app.get("/api/documents")
def list_documents(store: DocumentStore = Depends(_store)) -> list[dict]:
    return [_summary(r) for r in store.list()]


@app.post("/api/documents")
async def upload(request: Request, file: UploadFile = File(...), store: DocumentStore = Depends(_store)) -> dict:
    s = get_settings()
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED:
        raise HTTPException(415, "Upload a PDF or an image (PNG, JPG, TIFF, WebP).")
    data = await file.read()
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"File is larger than {s.max_upload_mb} MB.")
    uploads.check(client_ip(request), s.uploads_per_hour)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"upload{suffix}"
        path.write_bytes(data)
        return process(path, file.filename or path.name, store)


@app.post("/api/samples")
def load_samples(store: DocumentStore = Depends(_store)) -> list[dict]:
    existing = {r.get("file_name") for r in store.list()}
    out = []
    for path in sorted((STATIC / "samples").glob("*")):
        if path.suffix.lower() in ALLOWED and path.name not in existing:
            out.append(_summary(process(path, path.name, store)))
    return out


@app.get("/api/documents/{doc_id}")
def get_document(doc_id: str, store: DocumentStore = Depends(_store)) -> dict:
    try:
        return store.get(doc_id)
    except KeyError:
        raise HTTPException(404, "Document not found") from None


@app.get("/api/documents/{doc_id}/pages/{page}")
def page_image(doc_id: str, page: int, store: DocumentStore = Depends(_store)) -> FileResponse:
    try:
        return FileResponse(store.page_path(doc_id, page), media_type="image/png")
    except KeyError:
        raise HTTPException(404, "Page not found") from None


class FieldEdit(BaseModel):
    fields: dict


@app.patch("/api/documents/{doc_id}")
def edit_fields(doc_id: str, body: FieldEdit, store: DocumentStore = Depends(_store)) -> dict:
    """Human review: overwrite fields, re-run validation, remember that a person checked them."""
    try:
        record = store.get(doc_id)
    except KeyError:
        raise HTTPException(404, "Document not found") from None
    current = record["result"]["fields"]
    allowed = {k: v for k, v in body.fields.items() if k in FIELDS}
    merged = Extraction(**{**current, **allowed})
    from docintel.ocr import OcrResult

    report = validate(merged, OcrResult.from_dict(record["ocr"]))
    record["result"]["fields"] = merged.model_dump()
    record["result"]["validation"] = report.to_dict()
    record["edited"] = True
    record.setdefault("edits", []).append({"fields": sorted(allowed), "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    return store.save(doc_id, record)


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: str, store: DocumentStore = Depends(_store)) -> dict:
    store.delete(doc_id)
    return {"deleted": doc_id}


@app.get("/api/export.csv")
def export_csv(store: DocumentStore = Depends(_store)) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "file_name", *FIELDS, "needs_review", "edited"])
    for r in store.list():
        f = r["result"]["fields"]
        s = _summary(r)
        w.writerow([r["id"], r.get("file_name"), *[f.get(k) for k in FIELDS], s["needs_review"], s["edited"]])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=documents.csv"})


@app.get("/api/export.json")
def export_json(store: DocumentStore = Depends(_store)) -> Response:
    data = [{"id": r["id"], "file_name": r.get("file_name"), **r["result"]["fields"]} for r in store.list()]
    return Response(json.dumps(data, indent=1, ensure_ascii=False), media_type="application/json",
                    headers={"Content-Disposition": "attachment; filename=documents.json"})


class Ask(BaseModel):
    question: str
    mode: str = "agent"


@app.post("/api/ask")
def ask(body: Ask, request: Request, store: DocumentStore = Depends(_store)) -> dict:
    s = get_settings()
    if not s.has_llm:
        raise HTTPException(503, "Question answering needs an LLM key (GROQ_API_KEY).")
    q = body.question.strip()
    if not q or len(q) > 500:
        raise HTTPException(422, "Ask a question of up to 500 characters.")
    questions.check(client_ip(request), s.questions_per_hour)
    col = store.collection()
    if not col.docs:
        raise HTTPException(409, "Upload or load documents first.")
    try:
        client = ChatClient()
        return rag.answer(q, col, client) if body.mode == "rag" else agent.answer(q, col, client)
    except LLMUnavailable as exc:
        raise HTTPException(503, f"The language model is busy right now. Try again in a minute. ({exc})") from None


@app.get("/api/evaluation")
def evaluation() -> dict:
    path = STATIC / "evaluation.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
