# docintel

**Read receipts and invoices, check every extracted field against the document, and ask questions across all of them.**

Upload a PDF, scan or photo. docintel reads it (PDF text layer or Tesseract OCR), extracts the fields with an
LLM as schema-checked JSON, and then verifies each value against the document itself: is it printed there, do the
amounts add up, is it the total and not the cash handed over? Problems trigger one automatic repair round; anything
still unconfirmed is marked for human review, and corrections are re-checked. Questions across documents ("How much
did I spend in November?") are answered by an agent that writes SQL over the extracted fields, so totals and counts
are exact rather than limited to the top-k retrieved chunks.

**Live demo:** _added after deployment_

<!-- RESULTS:START -->
## Results

![Field extraction accuracy](docs/images/extraction_accuracy.png)

51 SROIE receipts (ICDAR 2019), the same receipts for every method, from a fixed random subset of 100; LLM
`openai/gpt-oss-120b` on Groq; exact match after normalising case and spaces. Full table: [eval/RESULTS.md](eval/RESULTS.md).

| Method | Company | Address | Date | Total | Tokens/doc |
|---|---|---|---|---|---|
| Rules, Tesseract OCR | 33% | 14% | 67% | 51% | 0 |
| LLM, Tesseract OCR | 57% | 27% | 71% | 63% | 1,346 |
| LLM + validation, Tesseract OCR | 53% | 29% | 69% | 61% | 2,152 |
| Rules, dataset's own transcription | 61% | 41% | 96% | 76% | 0 |

What this shows:

- **The LLM clearly beats the rule baseline** on the same OCR text (company +24 points, address +13, total +12).
- **The validation step did not improve accuracy at this scale.** It changed 11 of 204 fields (4 better, 7 worse),
  which is within run-to-run noise, and it flagged only 5 of the 96 wrong fields. Most errors are OCR misreads that are
  still "printed" in the misread text, so a grounding check cannot see them.
- **OCR is the bottleneck.** The same rules score 76% instead of 51% on totals when given the dataset's clean
  transcription. With partial-credit matching, company and address reach 0.89 and 0.93, so many exact-match misses are
  single-character OCR errors. The next step is better OCR (or a vision-language model reading the image directly).
- The validation step still earns its place in the product: it shows the reviewer which line each value came from and
  marks totals that do not add up, which matters more for invoices than for these short receipts.

The full run stopped at 51 of 100 receipts on the free tier's daily token limit; partial runs are compared on the shared
receipts, never padded. The question-answering comparison (one-shot RAG vs the SQL agent, 27 questions) will be added
here once both modes have run on the same model.
<!-- RESULTS:END -->

## How it works

```
PDF / image ──► OCR ──────────────► LLM extraction ──► validation ──► (repair once) ──► fields + status
               text layer or          JSON schema,      grounding:       issues sent        verified /
               Tesseract, a box       line ids as       value printed?   back to the        needs review
               per line               evidence          arithmetic:      model                    │
                                                        subtotal+tax,                             ▼
                                                        items, cash ≠ total            DuckDB tables + BM25 index
                                                                                                  │
                                        question ──► SQL agent (run_sql, search_text) ──► answer with [doc] citations
                                                └──► one-shot RAG (top-4 documents)   ──► baseline for comparison
```

| Part | Where | What it does |
|---|---|---|
| OCR | `src/docintel/ocr.py` | PDF text layer (pypdfium2) for digital PDFs, Tesseract for scans; every line keeps its page and box |
| Extraction | `src/docintel/extract/` | rule-based baseline, and LLM extraction with a fixed JSON schema and evidence line ids |
| Validation | `src/docintel/validate.py` | grounding (fuzzy match to cited lines), dates, amounts on the page, cash/change vs total, subtotal + tax, line items |
| Pipeline | `src/docintel/pipeline.py` | `rules`, `llm`, `llm+validate` (one repair round when the validator finds errors) |
| Q&A | `src/docintel/qa/` | DuckDB tables + own BM25; tool-calling SQL agent (read-only guard) and one-shot RAG |
| LLM client | `src/docintel/llm.py` | OpenAI-compatible (Groq by default): JSON mode, rate-limit waits, fallback model, token accounting |
| API + UI | `src/docintel/api/`, `src/docintel/web/` | FastAPI; review screen that highlights where each field was read, corrections, CSV/JSON export, Ask, Evaluation |
| Evaluation | `eval/` | SROIE receipts, field-level exact match, Q&A gold answers from labels, report + charts |

## Run it

```bash
pip install -e ".[dev]"            # plus Tesseract: apt install tesseract-ocr / brew install tesseract
export GROQ_API_KEY=...            # optional: without a key, extraction falls back to the rule baseline
# LLM_MODEL defaults to openai/gpt-oss-120b (fallback openai/gpt-oss-20b)
uvicorn docintel.api.main:app --reload
# open http://localhost:8000 and click "Load 3 sample documents"
pytest -q                          # unit and API tests with a mocked LLM
```

Docker: `docker build -f docker/Dockerfile -t docintel . && docker run -p 8080:8080 -e GROQ_API_KEY=... docintel`

## Evaluation

```bash
python eval/prepare_sroie.py       # downloads SROIE from GitHub, picks 100 receipts (seed 7), runs OCR
python eval/make_questions.py      # 27 questions with answers computed from the labels
python eval/run_extraction.py --modes rules llm llm+validate --ocr tesseract
python eval/run_extraction.py --modes rules --ocr reference
python eval/run_qa.py              # one-shot RAG vs SQL agent
python eval/report.py              # eval/RESULTS.md, charts in docs/images
```

Scoring: exact match after normalising case and spaces (company, address), dates compared as ISO dates, totals as
numbers. "Reference OCR" uses the dataset's own transcription, to separate OCR errors from extraction errors. The
receipt images are not part of this repository.

## Deploy (Google Cloud Run)

`bash scripts/deploy_cloudrun.sh` from Cloud Shell: builds with Cloud Build, stores documents in a Cloud Storage
bucket mounted at `/data`, reads the Groq key from Secret Manager, scales to zero (max 1 instance), and limits
uploads and questions per IP.

## Design notes

- **Evidence over trust.** The model must cite the OCR lines it used; the validator re-finds every value in the
  document and overrides wrong citations. The UI highlights those lines, so a reviewer checks a field in a second.
- **Arithmetic is free verification.** Receipts carry their own checksums (items → subtotal → tax → total). Using
  them catches OCR misreads such as 14.30 read as 14.38, and the classic cash-tendered-as-total mistake.
- **SQL for aggregates.** RAG only sees k documents, so "total spend in March" over 100 receipts cannot work by
  retrieval. The agent queries the extracted table instead and searches text only for what the table lacks.
- **Privacy.** Each browser gets its own workspace; nothing is shared between visitors.

## License

MIT
