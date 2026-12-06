from pathlib import Path

import pytest
from fastapi.testclient import TestClient

SAMPLES = Path(__file__).resolve().parents[1] / "src" / "docintel" / "web" / "static" / "samples"
needs_tesseract = pytest.mark.skipif(__import__("shutil").which("tesseract") is None, reason="tesseract not installed")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "")
    from docintel import config, store

    config.get_settings.cache_clear()
    store.get_store.cache_clear()
    from docintel.api.main import app

    yield TestClient(app)
    config.get_settings.cache_clear()
    store.get_store.cache_clear()


def test_info_and_empty_list(client):
    assert client.get("/api/info").json()["llm"] is False
    assert client.get("/api/documents").json() == []


def test_upload_pdf_review_export_delete(client):
    with open(SAMPLES / "invoice_nordlicht_software.pdf", "rb") as f:
        rec = client.post("/api/documents", files={"file": ("invoice.pdf", f, "application/pdf")}).json()
    assert rec["ocr"]["engine"] == "pdf-text"
    fields = rec["result"]["fields"]
    assert fields["vendor_name"] == "Nordlicht Software GmbH"
    assert fields["date"] == "2026-11-14" and fields["total"] == 1125.15
    assert client.get(f"/api/documents/{rec['id']}/pages/0").headers["content-type"] == "image/png"

    edited = client.patch(f"/api/documents/{rec['id']}", json={"fields": {"currency": "EUR"}}).json()
    assert edited["edited"] and edited["result"]["fields"]["currency"] == "EUR"
    csv_text = client.get("/api/export.csv").text
    assert "Nordlicht Software GmbH" in csv_text and "EUR" in csv_text

    client.delete(f"/api/documents/{rec['id']}")
    assert client.get("/api/documents").json() == []


def test_workspaces_are_separate(client):
    with open(SAMPLES / "invoice_nordlicht_software.pdf", "rb") as f:
        client.post("/api/documents", files={"file": ("a.pdf", f, "application/pdf")},
                    headers={"X-Workspace": "workspace-one-123"})
    assert len(client.get("/api/documents", headers={"X-Workspace": "workspace-one-123"}).json()) == 1
    assert client.get("/api/documents", headers={"X-Workspace": "workspace-two-456"}).json() == []


@needs_tesseract
def test_scanned_receipt(client):
    with open(SAMPLES / "receipt_werkzeug_kuhn.jpg", "rb") as f:
        rec = client.post("/api/documents", files={"file": ("r.jpg", f, "image/jpeg")}).json()
    assert rec["ocr"]["engine"] == "tesseract"
    assert rec["result"]["fields"]["total"] == 30.56


def test_rejects_bad_files_and_ask_without_llm(client):
    assert client.post("/api/documents", files={"file": ("x.txt", b"hi", "text/plain")}).status_code == 415
    assert client.post("/api/ask", json={"question": "total?"}).status_code == 503
