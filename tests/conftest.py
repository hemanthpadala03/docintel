import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from docintel.llm import Usage  # noqa: E402
from docintel.ocr import Line, OcrResult  # noqa: E402

RECEIPT = [
    "tan woon yann", "BOOK TA.K (TAMAN DAYA) SDN BHD", "789417-W", "NO.53 55,57 & 59, JALAN SAGU 18,",
    "TAMAN DAYA,", "81100 JOHOR BAHRU,", "JOHOR.", "Document No : TD01167104", "Date: 25/12/2018 8:13:39 PM",
    "KF MODELLING CLAY KIDDY FISH 1 PC * 9.00 9.00", "Total : 9.00", "Cash 10.00", "Change 1.00",
]


@pytest.fixture
def receipt_ocr() -> OcrResult:
    lines = [Line(i, t, 0, (0, i * 20, 300, i * 20 + 18)) for i, t in enumerate(RECEIPT)]
    return OcrResult(lines, [(400, 600)], "test")


class FakeClient:
    """Replays scripted responses: dicts become JSON content, SimpleNamespace messages are returned as-is."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def complete(self, messages, json_mode=False, tools=None, **kw):
        self.calls.append({"messages": messages, "tools": tools})
        r = self.responses.pop(0)
        msg = r if isinstance(r, SimpleNamespace) else SimpleNamespace(content=json.dumps(r) if isinstance(r, dict)
                                                                      else r, tool_calls=None)
        return msg, Usage(100, 20, 1, 0.1, ["fake"])

    def complete_json(self, messages, **kw):
        msg, u = self.complete(messages, json_mode=True)
        return json.loads(msg.content), u


@pytest.fixture
def fake_client():
    return FakeClient
