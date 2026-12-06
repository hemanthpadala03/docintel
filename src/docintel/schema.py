"""The fields extracted from a receipt or invoice."""

from __future__ import annotations

from pydantic import BaseModel, Field


class LineItem(BaseModel):
    description: str = ""
    quantity: float | None = None
    unit_price: float | None = None
    amount: float | None = None


class Extraction(BaseModel):
    vendor_name: str | None = None
    vendor_address: str | None = None
    document_number: str | None = None
    date: str | None = Field(None, description="ISO date YYYY-MM-DD")
    currency: str | None = None
    subtotal: float | None = None
    tax: float | None = None
    total: float | None = None
    line_items: list[LineItem] = Field(default_factory=list)
    # line ids (from the OCR) that each field was read from
    evidence: dict[str, list[int]] = Field(default_factory=dict)


FIELDS = ["vendor_name", "vendor_address", "document_number", "date", "currency", "subtotal", "tax", "total"]
TEXT_FIELDS = ["vendor_name", "vendor_address", "document_number"]
AMOUNT_FIELDS = ["subtotal", "tax", "total"]
