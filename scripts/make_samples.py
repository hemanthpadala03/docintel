"""Generate the three demo documents (invented companies): one digital PDF invoice, two scanned-style receipts.

    python scripts/make_samples.py   (needs matplotlib; output goes to src/docintel/web/static/samples)
"""

from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parents[1] / "src" / "docintel" / "web" / "static" / "samples"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_B = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


def invoice_pdf(path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    matplotlib.rcParams["pdf.fonttype"] = 42
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(8.27, 11.69))
    t = fig.text
    t(0.08, 0.93, "Nordlicht Software GmbH", fontsize=17, weight="bold")
    t(0.08, 0.905, "Lindenweg 12, 52062 Aachen, Germany", fontsize=10)
    t(0.08, 0.888, "VAT ID DE 812 345 678", fontsize=9, color="#555")
    t(0.62, 0.93, "INVOICE", fontsize=20, weight="bold")
    t(0.62, 0.905, "Invoice No: NS-2026-0147", fontsize=10)
    t(0.62, 0.888, "Invoice date: 14.11.2026", fontsize=10)
    t(0.62, 0.871, "Due date: 28.11.2026", fontsize=10)
    t(0.08, 0.83, "Bill to: Kesselring Logistik AG, Hafenstrasse 3, 47119 Duisburg", fontsize=10)
    y = 0.77
    t(0.08, y, "Description", weight="bold", fontsize=10)
    for x, h in [(0.58, "Qty"), (0.68, "Unit price"), (0.84, "Amount")]:
        t(x, y, h, weight="bold", fontsize=10)
    items = [("Document extraction API, monthly plan", 1, 450.00), ("Additional pages (per 1,000)", 3, 38.50),
             ("Onboarding workshop (hours)", 4, 95.00)]
    for desc, qty, price in items:
        y -= 0.03
        t(0.08, y, desc, fontsize=10)
        t(0.58, y, f"{qty}", fontsize=10)
        t(0.68, y, f"{price:,.2f}", fontsize=10)
        t(0.84, y, f"{qty * price:,.2f}", fontsize=10)
    sub = sum(q * p for _, q, p in items)
    vat = round(sub * 0.19, 2)
    for label, val in [("Subtotal", sub), ("VAT 19%", vat), ("Total EUR", sub + vat)]:
        y -= 0.035
        t(0.62, y, label, fontsize=11, weight="bold" if label.startswith("Total") else "normal")
        t(0.84, y, f"{val:,.2f}", fontsize=11, weight="bold" if label.startswith("Total") else "normal")
    t(0.08, 0.12, "Payment within 14 days to IBAN DE00 0000 0000 0000 0000 00. Thank you for your business.",
      fontsize=9)
    fig.savefig(path)
    plt.close(fig)


def receipt(path: Path, lines: list[tuple[str, bool]], seed: int, angle: float) -> None:
    rnd = random.Random(seed)
    font, bold = ImageFont.truetype(MONO, 22), ImageFont.truetype(MONO_B, 24)
    w, h = 560, 70 + 34 * len(lines)
    img = Image.new("L", (w, h), 246)
    d = ImageDraw.Draw(img)
    y = 35
    for text, is_bold in lines:
        f = bold if is_bold else font
        x = (w - d.textlength(text, font=f)) / 2 if is_bold else 30
        d.text((x, y), text, fill=rnd.randint(20, 60), font=f)
        y += 34
    for _ in range(1800):  # paper grain
        d.point((rnd.randrange(w), rnd.randrange(h)), fill=rnd.randint(170, 230))
    img = img.filter(ImageFilter.GaussianBlur(0.6)).rotate(angle, expand=True, fillcolor=255)
    img.convert("RGB").save(path, quality=88)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    invoice_pdf(OUT / "invoice_nordlicht_software.pdf")
    receipt(OUT / "receipt_cafe_lindenblatt.jpg", [
        ("CAFE LINDENBLATT", True), ("Pontstrasse 41, 52062 Aachen", False), ("Tel 0241 555 0182", False),
        ("Beleg Nr. 20931", False), ("Datum: 03.12.2026 09:41", False), ("", False),
        ("2 x Cappuccino         7.80", False), ("1 x Croissant          2.60", False),
        ("1 x Orange juice       3.90", False), ("", False), ("Subtotal              14.30", False),
        ("incl. VAT 7%           0.94", False), ("TOTAL EUR             14.30", True),
        ("Card                  14.30", False),
        ("Thank you!", True)], seed=3, angle=1.2)
    receipt(OUT / "receipt_werkzeug_kuhn.jpg", [
        ("WERKZEUG KUHN", True), ("Eisenbahnweg 7, 52068 Aachen", False), ("Receipt No: WK-55812", False),
        ("Date: 28/11/2026  16:05", False), ("", False), ("Drill bits set 10pc    19.99", False),
        ("Wood screws 4x40       4.49", False), ("Wall plugs 8mm x50     3.29", False),
        ("Masking tape           2.79", False), ("", False), ("TOTAL                 30.56", True),
        ("CASH                  50.00", False), ("CHANGE                19.44", False),
        ("Goods once sold are not returnable", False)], seed=5, angle=-0.8)
    print("samples written to", OUT)


if __name__ == "__main__":
    main()
