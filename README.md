# doc-extract

Multilingual receipt & invoice extraction (**Uzbek Latin/Cyrillic, Russian, Korean, English**) —
benchmarking classic OCR pipelines against the newest OCR vision-language models on **real phone
photos of receipts**, not just clean PDFs.

> Public OCR leaderboards (e.g. OmniDocBench) measure Chinese/English documents.
> This project asks a different question: **which model actually works on Uzbek receipts?**

🚧 Work in progress — results table coming soon.

## Models under test

| Model | Type | Size | License |
|---|---|---|---|
| PP-OCRv6 (Baidu) | classic det + rec pipeline | small | Apache-2.0 |
| PaddleOCR-VL-1.6 (Baidu) | OCR-VLM | 0.96B | Apache-2.0 |
| Xiaomi-OCR-0 (Xiaomi) | OCR-VLM | 0.87B | Apache-2.0 |

## Data

| Dataset | Language | Receipts | Used for |
|---|---|---|---|
| Synthetic (this repo, `data_gen/`) | uz-Latn, uz-Cyrl, ru, ko, en | unlimited | training, sanity checks |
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
- [ ] Benchmark harness: CER, field accuracy, latency, memory
- [ ] PP-OCRv6 vs PaddleOCR-VL-1.6 vs Xiaomi-OCR-0
- [ ] Fine-tune a small VLM on synthetic + real data
- [ ] FastAPI service + Gradio demo
