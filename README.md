# doc-extract

Multilingual receipt & invoice extraction (**Uzbek Latin, Russian, English**) —
benchmarking classic OCR pipelines against the newest OCR vision-language models on **real phone
photos of receipts**, not just clean PDFs.

> Public OCR leaderboards (e.g. OmniDocBench) measure Chinese/English documents.
> This project asks a different question: **which model actually works on Uzbek receipts?**

🚧 Work in progress.

## Results so far: classic OCR on 72 real Uzbek receipt photos

Engine: PP-OCRv6 small detector + PP-OCRv5 Cyrillic recognizer + angle classifier + mixed-script fixer,
ONNX Runtime on an Apple M2 CPU, **1.2 s per photo**. "Read" = the value appears in the OCR text
(an upper bound for any rule-based extractor).

| Value on the receipt | Read | | Value | Read |
|---|---|---|---|---|
| Total | **99%** | | Fiscal sign | 89% |
| Receipt number | 94% | | Item prices | 88% |
| Item names (≤20% char errors) | 92% | | Shop name | 86% |
| Date | 90% | | Tax ID | 78% |

What moved the numbers (each change measured on its own):

| Change | Effect |
|---|---|
| Angle classifier on | total 71% → 99%; sideways photos 7% → 100% |
| Mixed-script fixer (`Фaйз` → `Файз`) | shop name 81% → 86% |
| Medium detector | dates 90% → 97%, but 2.5× slower (kept as an option) |
| CoreML execution provider | 3.3× slower (dynamic shapes) — rejected |
| Larger recognition batches | slower (padding to widest crop) — rejected |
| Downscale to 1280 px | −11 pts on receipt numbers — rejected |

Recognizer choice on synthetic receipts (CER, lower is better): PP-OCRv5 Cyrillic 1.6% overall
(en 1.2%, ru 2.7%, uz-Latn 0.9%) vs PP-OCRv6 17.8% (cannot output Cyrillic at all).

## Evaluation protocol (dev / sealed test)

Rules are written ONLY from failures on **dev** data. **Test** data is never inspected: its
per-receipt results are deleted after scoring and only aggregate numbers are kept. Test is
measured once before and once after an optimization round, and both numbers are reported.

| Set | Role | Split rule |
|---|---|---|
| Uzbek fiscal receipts (72 photos / 51 receipts) | dev (already inspected, in-sample) | dataset author's split |
| SROIE dev (283 receipts / 105 shops) | dev | hash of normalized **shop** name |
| CORD validation (98 receipts) | dev | official CORD split |
| **SROIE test (428 receipts / 113 shops)** | **sealed test** | no shop appears in both halves |
| **CORD test (95 receipts)** | **sealed test** | official CORD split |

Splitting SROIE by receipt id leaked: 508 of 711 receipts came from shops in both halves.
Known mild contaminations: CORD test was used while building its loader; SROIE date
formats shaped `parse_date`.

**Sealed baseline** (commit ed0f12c, PP-OCRv6 small + v5 Cyrillic + rules, before generalization work):

| Field | SROIE test | CORD test |
|---|---|---|
| Total | 67% | 67% |
| Date | 95% | — |
| Shop name | 57% | — |
| VAT | — | 5% |
| Items F1 | — | 22% |

## Models under test

| Model | Type | Size | License |
|---|---|---|---|
| PP-OCRv6 det + PP-OCRv5 Cyrillic rec (Baidu) | classic det + rec pipeline | ~30 MB | Apache-2.0 |
| PaddleOCR-VL-1.6 (Baidu) | OCR-VLM | 0.96B | Apache-2.0 |
| Xiaomi-OCR-0 (Xiaomi) | OCR-VLM | 0.87B | Apache-2.0 |

## Data

| Dataset | Language | Receipts | Used for |
|---|---|---|---|
| Synthetic (this repo, `data_gen/`) | uz-Latn, ru, en | unlimited | training, sanity checks |
| [Uzbek fiscal receipts](https://github.com/Adilov001/receipt-ocr) | uz-Latn, uz/ru mixed | 51 (163 photos) | evaluation only (no license → not redistributed) |
| [CORD v2](https://huggingface.co/datasets/naver-clova-ix/cord-v2) | id/en | 100 (test) | evaluation |
| [SROIE](https://huggingface.co/datasets/Voxel51/scanned_receipts) | en | 712 | evaluation |

All datasets are converted into one schema (`schemas/documents.py`) by adapters in `loaders/`.

## Design

```
image ──► engine (PP-OCRv6 | OCR-VLM) ──► Receipt JSON ──► business checks ──► metrics
                                            (Pydantic)      (Σ items = total,
                                                             VAT, tax-ID format)
```

- **One output contract** (`Receipt`, Pydantic): every engine is compared on the same fields.
- **Decimal, not float** for money; dates normalized to ISO; amounts like `20 500,00` / `50.000` / `$3.49` parsed by `schemas/normalize.py`.
- **Schema errors vs business warnings**: wrong shape → reject; inconsistent numbers → warn & flag for review.
  The same checks audit dataset labels (found ~6% inconsistent labels in CORD test).
- **Synthetic data with free labels**: render the label → image, record word boxes, augment
  (perspective, shadow, blur, JPEG) and transform boxes with the same homography.

## Quick start

```bash
uv sync                                   # Python 3.12 env
uv run pytest                             # tests
uv run python -m data_gen.generate --n 20 --out data/samples --save-clean
uv run python scripts/download_external.py cord sroie
uv run python -m loaders.cord
```

## Roadmap

- [x] Schema, business checks, normalizers
- [x] Synthetic multilingual receipt generator
- [x] Real-data loaders (Uzbek, CORD, SROIE)
- [x] Text benchmark: line-matched CER on synthetic, field read-rate on real photos, latency
- [x] Classic engine tuned (angle classifier, mixed-script fixer)
- [ ] Field extraction rules: OCR lines → Receipt
- [ ] PP-OCRv6 vs PaddleOCR-VL-1.6 vs Xiaomi-OCR-0
- [ ] Fine-tune a small VLM on synthetic + real data
- [ ] FastAPI service + Gradio demo
