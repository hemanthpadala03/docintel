import json
from types import SimpleNamespace

from docintel.ocr import Line, OcrResult
from docintel.qa import agent, rag
from docintel.qa.store import Collection, Doc
from docintel.schema import Extraction


def _col():
    docs = []
    for i, (vendor, date, total) in enumerate([("ALPHA MART", "2018-03-01", 10.0), ("ALPHA MART", "2018-03-09", 5.5),
                                               ("BETA BOOKS", "2018-04-02", 20.0)]):
        ocr = OcrResult([Line(0, vendor, 0, (0, 0, 1, 1)), Line(1, f"TOTAL {total:.2f}", 0, (0, 2, 1, 3))],
                        [(10, 10)], "test")
        docs.append(Doc(f"d{i}", f"d{i}.jpg", ocr, Extraction(vendor_name=vendor, date=date, total=total)))
    return Collection(docs)


def test_sql_tables_and_guard():
    col = _col()
    con = col.sql()
    out = agent.run_sql(con, "SELECT SUM(total) FROM documents WHERE vendor_name ILIKE '%alpha%'")
    assert out["rows"] == [[15.5]]
    assert "error" in agent.run_sql(con, "DROP TABLE documents")
    assert "error" in agent.run_sql(con, "SELECT 1; DELETE FROM documents")


def test_agent_tool_loop(fake_client):
    query = "SELECT COUNT(*) FROM documents WHERE vendor_name ILIKE '%alpha%'"
    call = SimpleNamespace(id="c1", function=SimpleNamespace(name="run_sql", arguments=json.dumps({"query": query})))
    client = fake_client([SimpleNamespace(content="", tool_calls=[call]), "Two receipts [doc:d0] [doc:d1]\nANSWER: 2"])
    res = agent.answer("How many receipts from Alpha Mart?", _col(), client)
    assert res["steps"] == 2 and res["answer"].endswith("ANSWER: 2")
    tool_msg = client.calls[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and json.loads(tool_msg["content"])["rows"] == [[2]]


def test_rag_retrieves_relevant_docs(fake_client):
    res = rag.answer("total at beta books", _col(), fake_client(["It was 20.00 [doc:d2]\nANSWER: 20"]), k=2)
    assert res["docs"][0] == "d2"
