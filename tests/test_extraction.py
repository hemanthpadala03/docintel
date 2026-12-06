from docintel.extract import rules
from docintel.normalize import parse_amount, parse_date, similarity
from docintel.pipeline import run
from docintel.schema import Extraction
from docintel.validate import validate

GOOD = {"vendor_name": "BOOK TA.K (TAMAN DAYA) SDN BHD",
        "vendor_address": "NO.53 55,57 & 59, JALAN SAGU 18, TAMAN DAYA, 81100 JOHOR BAHRU, JOHOR.",
        "document_number": "TD01167104", "date": "2018-12-25", "currency": "MYR", "subtotal": None, "tax": None,
        "total": 9.0, "line_items": [{"description": "KF MODELLING CLAY KIDDY FISH", "quantity": 1,
                                      "unit_price": 9.0, "amount": 9.0}],
        "evidence": {"vendor_name": [1], "vendor_address": [3, 4, 5, 6], "date": [8], "total": [10]}}


def test_parsing():
    assert parse_amount("RM 1,234.50") == 1234.5
    assert parse_amount("1.234,50") == 1234.5
    assert parse_amount("9,00") == 9.0
    assert parse_date("25/12/2018 8:13 PM") == "2018-12-25"
    assert parse_date("12 Mar 2018") == "2018-03-12"
    assert parse_date("2018-03-12") == "2018-03-12"
    assert parse_date("no date") is None
    assert similarity("Book  Ta.K sdn bhd.", "BOOK TA.K SDN BHD") == 1.0


def test_rules_baseline(receipt_ocr):
    ex = rules.extract(receipt_ocr)
    assert ex.vendor_name == "BOOK TA.K (TAMAN DAYA) SDN BHD"
    assert ex.date == "2018-12-25"
    assert ex.total == 9.0
    assert ex.document_number == "TD01167104"


def test_validation_accepts_grounded_fields(receipt_ocr):
    rep = validate(Extraction(**GOOD), receipt_ocr)
    assert not rep.errors
    assert rep.status["vendor_name"] == rep.status["total"] == rep.status["date"] == "verified"


def test_validation_flags_invented_values(receipt_ocr):
    bad = dict(GOOD, total=19.0, vendor_name="ACME STORE", date="2019-01-01")
    rep = validate(Extraction(**bad), receipt_ocr)
    fields = {i.field for i in rep.errors}
    assert {"total", "vendor_name", "date"} <= fields


def test_llm_with_repair_fixes_a_wrong_total(receipt_ocr, fake_client):
    client = fake_client([dict(GOOD, total=10.0), GOOD])  # first answer takes cash tendered, repair fixes it
    res = run(receipt_ocr, "llm+validate", client)
    assert res.repaired and res.extraction.total == 9.0
    repair_note = client.calls[1]["messages"][-1]["content"]
    assert "10.00" in repair_note
    assert res.usage.calls == 2


def test_llm_without_validation_keeps_first_answer(receipt_ocr, fake_client):
    res = run(receipt_ocr, "llm", fake_client([dict(GOOD, total=10.0)]))
    assert res.extraction.total == 10.0 and not res.repaired
