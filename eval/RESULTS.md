# Evaluation results

Field extraction: 51 SROIE (ICDAR 2019) receipts, the same receipts for every method, from a fixed random subset of 100 (seed 7); LLM: openai/gpt-oss-120b. Exact match after normalising case and spaces; dates compared as ISO dates, totals as numbers. Regenerate with `python eval/report.py`.

## Field extraction

| Method | Company | Address | Date | Total | All four | Tokens/doc | LLM calls/doc | s/doc |
|---|---|---|---|---|---|---|---|---|
| Rules (Tesseract OCR) | 33% | 14% | 67% | 51% | 2% | 0 | 0.00 | 0.00 |
| LLM (Tesseract OCR) | 57% | 27% | 71% | 63% | 12% | 1346 | 1.00 | 6.88 |
| LLM + validation (Tesseract OCR) | 53% | 29% | 69% | 61% | 10% | 2152 | 1.53 | 11.29 |
| Rules (reference OCR) | 61% | 41% | 96% | 76% | 12% | 0 | 0.00 | 0.00 |

Validator flags (LLM + validation, Tesseract): 5 wrong fields flagged as unverified, 4 correct fields flagged, 91 wrong fields not flagged. 25 documents went through the repair round.
