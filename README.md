# doc-extract

Receipt extraction for **Uzbek Latin, Russian and English** receipts: a classic OCR pipeline
(PP-OCR + rules) benchmarked on **real phone photos**, to be compared with the newest OCR
vision-language models (PaddleOCR-VL-1.6, Xiaomi-OCR-0).

> Public OCR leaderboards (e.g. OmniDocBench) measure Chinese/English documents.
> This project asks a different question: **which approach actually works on Uzbek receipts?**

🚧 Work in progress. **Handoff notes for continuing on another machine are below:** start
with [Status](#status-at-a-glance), [Setup on a new machine](#setup-on-a-new-machine) and
[What to do next](#what-to-do-next).

---

## Status at a glance

| Area | State |
|---|---|
| Output schema (`Receipt`), business checks, normalizers | ✅ done, tested |
| Synthetic receipt generator (uz-Latn / ru / en, rotations, word + line boxes) | ✅ done |
| Real datasets: Uzbek fiscal receipts, CORD v2, SROIE (+ dev/test protocol) | ✅ done |
| Classic OCR engine: PP-OCRv6 detector + PP-OCRv5 Cyrillic recognizer (ONNX, CPU) | ✅ done, tuned |
| Page orientation, deskewed row grouping, rule-based field extraction | ✅ first version |
| Measurement: text CER, field accuracy, dev scoreboard, sealed test baselines | ✅ done |
| Error analysis round 1 (multi-agent, dev data) | ⚠️ partial: [docs/error-analysis-round1.md](docs/error-analysis-round1.md), **not implemented yet** |
| VLM engines (PaddleOCR-VL-1.6, Xiaomi-OCR-0) on Kaggle GPU | ⏳ not started |
| Fine-tuning, FastAPI service, Gradio demo | ⏳ not started |

**Tests:** `uv run pytest` → 111 passing.

---

## Setup on a new machine

Everything big (datasets, model files, OCR cache, results) is **git-ignored** and must be
rebuilt. Plan for ~1 GB of downloads and ~20 minutes of OCR.

```bash
# 1. Code + Python 3.12 environment (uv pins every package in uv.lock)
git clone https://github.com/Nodir0705/doc-extract.git && cd doc-extract
curl -LsSf https://astral.sh/uv/install.sh | sh      # or: pip install uv
uv sync
uv run pytest -q                                      # expect: 111 passed

# 2. Datasets -> data/external/ (resumable; re-run if the network drops)
uv run python scripts/download_external.py uzbek cord cord-val sroie

# 3. Synthetic benchmark (deterministic: same seed = same images)
uv run python -m data_gen.generate --n 90 --out data/bench_synth --seed 123

# 4. First scoreboard run OCRs every dev set and fills results/ocr_cache/ (~20 min on an M2 CPU).
#    RapidOCR downloads its ONNX models (~30 MB) on the first call.
uv run python -m eval.scoreboard --save baseline
```

**Fonts for the synthetic generator.** `data_gen/render.py` needs one font that covers
Latin + Cyrillic: macOS uses Arial Unicode automatically; on Linux install `fonts-noto-cjk`;
anywhere else set `DOC_FONT=/path/to/font.ttf`.

**Check your setup matches.** The dev scoreboard at the current commit should print
approximately (±1 receipt from different CPUs / ONNX builds):

| Field | Uzbek (72) | SROIE dev (283) | CORD val (98) | Synthetic (90) |
|---|---|---|---|---|
| Total | 95.8% | 73.9% | 75.5% | 95.6% |
| Date | 95.8% | 97.5% | — | 93.3% |
| VAT | 81.7% | — | 6.5% | 97.3% |
| Tax ID | 78.3% | — | — | 95.9% |
| Receipt number (fiscal) | 70.8% | — | — | — |
| Fiscal sign | 80.6% | — | — | — |
| Payment method | 98.5% | — | — | — |
| Shop legal name | 43.8% | 73.5% | — | 100% |
| Items F1 | 74.4% | — | 22.6% | 79.0% |

---

## How it works

```
photo ─► orient.py ─► PP-OCR (det v6 + rec v5 Cyrillic + angle cls) ─► postprocess.py ─► layout.py ─► extract_rules.py ─► Receipt
         upright        RapidOCR / ONNX Runtime, CPU                    mixed-alphabet      rows,        rules: total, date,     (Pydantic)
         page                                                           fix "Фaйз"          deskewed     VAT, IDs, items, ...
```

| Module | What it does |
|---|---|
| `schemas/documents.py` | The contract: `Receipt`, `LineItem`, `FiscalInfo`. Money is `Decimal`. |
| `schemas/checks.py` | Business checks (Σ items = total, VAT arithmetic, tax-ID length) → warnings |
| `schemas/normalize.py` | `parse_amount` ("20 500,00", "50.000", "20'350.00"), `parse_date` (day-first default) |
| `data_gen/` | Synthetic receipts: label first → render with word/line boxes → augment (perspective, shadow, blur, JPEG, 90/180/270°) |
| `loaders/` | Adapters: Uzbek fiscal receipts, CORD, SROIE → one `Sample` format |
| `engines/ppocr.py` | Classic OCR engine (settings documented with the measurements behind them) |
| `engines/orient.py` | Upright page: box shape (sideways) + angle-classifier vote (upside down) |
| `engines/layout.py` | OCR boxes → rows, after removing the page tilt |
| `engines/extract_rules.py` | Rule-based field extraction (voted total, payment fallback, fiscal IDs, items…) |
| `engines/cache.py` | OCR disk cache keyed by engine name + engine source hash + image |
| `eval/` | Metrics, benchmarks, scoreboard, failure dumps, error report |

### Measured engine decisions (72 real Uzbek photos)

| Change | Effect | Decision |
|---|---|---|
| PP-OCRv5 **Cyrillic** recognizer instead of PP-OCRv6 | synthetic CER 1.6% vs 17.8% (v6 cannot output Cyrillic) | ✅ |
| Angle classifier on | total read 71% → 99%; sideways photos 7% → 100% | ✅ |
| Mixed-script fixer (`Фaйз` → `Файз`, `ИHH` → `ИНН`) | shop name read 81% → 86% | ✅ |
| Medium detector | dates better, items/total worse, 2.5–5× slower | option only |
| CoreML execution provider | 3.3× **slower** (dynamic shapes) | ❌ |
| Larger recognition batches | slower (padding to the widest crop) | ❌ |
| Downscale to 1280 px | −11 pts on receipt numbers | ❌ |

---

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

**Sealed baseline** (commit ed0f12c, before generalization work):

| Field | SROIE test | CORD test |
|---|---|---|
| Total | 67% | 67% |
| Date | 95% | — |
| Shop name | 57% | — |
| VAT | — | 5% |
| Items F1 | — | 22% |

The gap between Uzbek dev (total 96%) and the sealed sets (67%) is the honest picture: the
rules fit Uzbek fiscal layouts and do not yet generalize to unseen layouts.

### Commands

```bash
uv run python -m eval.scoreboard --compare baseline            # after every change: deltas per dev set
uv run python -m eval.run_field_eval --data uzbek               # per-split table (also: sroie --split dev, cord-val, synth)
uv run python -m eval.dump_failures --data sroie --fields total date merchant_name   # dev failures only
uv run python -m eval.error_report total vat                    # list failures of the last Uzbek run
uv run python -m eval.run_text_eval --recs v6 cyrillic          # recognizer CER on synthetic
uv run python -m eval.run_uzbek_eval                            # "was it read at all" on real Uzbek photos
# Sealed test, ONCE at the end of a round:
uv run python -m eval.run_field_eval --data sroie --split test
uv run python -m eval.run_field_eval --data cord
```

---

## What to do next

In priority order. Keep the protocol: one change at a time, measure with the scoreboard,
keep it only if dev improves and no dev set regresses by more than one receipt.

1. **Implement error-analysis round 1** ([docs/error-analysis-round1.md](docs/error-analysis-round1.md)).
   28 proposals from 6 analysts (date, VAT, items, shop name, Uzbek IDs, upstream). Only the
   date proposals were reviewed (network failures stopped the rest), and the **total** analyst
   never finished, so treat them as unreviewed ideas. Suggested order:
   - **Upstream first** (changes every downstream row, invalidates the OCR cache):
     upside-down pages that `orient.py` misses (CORD: `66627 | Grand Total`), numbers split
     across cells (`TOTAL | 20 | 000`).
   - **Total:** take the amount **after** the keyword, never before it (`1 Total | 20.000` → 1 today).
   - **VAT:** English `TAX`/`GST` keywords; tax line between Subtotal and Total found by
     arithmetic (subtotal + service + tax = total); sum of per-item VAT when no total VAT line.
   - **Date:** damaged separators (`03 11.2026`, `06-05~2018`), date glued to a counter.
   - **Items:** quantity-first rows without an `x` (`2 | ITEM NAME | 40.000`).
2. **Measure the sealed test once** and add the "after" column to the table above.
3. **VLM engines on Kaggle** (free GPU): PaddleOCR-VL-1.6 and Xiaomi-OCR-0 behind the same
   `Receipt` output, scored with `eval/field_metrics.py`. Compare on the sealed sets; on the
   Uzbek set the comparison is biased toward the rules (they were tuned on it). Upload the
   Uzbek data only as a **private** Kaggle dataset.
4. **Collect 15–20 fresh Uzbek receipts** (mask names, card numbers, personal IDs) as a truly
   unseen Uzbek test set. This is the most valuable data the project can get.
5. Fine-tune a small VLM on synthetic + real data; FastAPI service + Gradio demo.

Open decisions already taken: `merchant_name` = legal registered name, `merchant_brand` =
name customers see; `receipt_number` = **fiscal** number (the one in the soliq.uz QR link).

---

## Data and privacy rules

| Dataset | Language | Receipts | License / use |
|---|---|---|---|
| Synthetic (`data_gen/`) | uz-Latn, ru, en | unlimited | ours |
| [Uzbek fiscal receipts](https://github.com/Adilov001/receipt-ocr) | uz-Latn, uz/ru mixed | 51 (163 photos) | **no license → private evaluation only, never redistribute** |
| [CORD v2](https://huggingface.co/datasets/naver-clova-ix/cord-v2) | id/en | 100 val + 100 test | CC-BY-4.0 |
| [SROIE](https://huggingface.co/datasets/Voxel51/scanned_receipts) | en (Malaysia) | 712 | CC-BY-4.0 |

- `data/`, `models/` and `results/` are git-ignored. Never commit receipt images, OCR dumps
  or per-receipt results.
- Uzbek receipts contain personal data (14-digit PINFL of individual entrepreneurs, names).
  Anything published from them (docs, tests) must use masked or made-up values.

## Known gotchas

- **Unstable network** (phone hotspot): downloads resume; long multi-agent runs failed
  repeatedly. Keep agent tasks short; workflow runs are resumable only on the machine that
  started them.
- **RapidOCR call options are sticky**: `ocr(img, use_rec=False)` changes later calls too, so
  `engines/ppocr.py` passes every switch explicitly.
- **OCR cache**: keyed by engine name + engine source files + image. Changing `engines/*.py`
  (except `extract_rules.py`) re-runs OCR automatically.
- **zsh** does not split `$var` into words: use `$=var` or pass arguments directly.

## Design notes

- **One output contract** (`Receipt`, Pydantic): every engine is compared on the same fields.
- **Decimal, not float** for money; dates normalized to ISO.
- **Schema errors vs business warnings**: wrong shape → reject; inconsistent numbers → warn.
  The same checks audited dataset labels (~6% inconsistent labels in CORD test).
- **Synthetic data with free labels**: render the label → image, record word and line boxes,
  augment, and transform the boxes with the same matrix.
