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
| Page orientation, deskewed row grouping, rule-based field extraction | ✅ round 1 done |
| Measurement: text CER, field accuracy, dev scoreboard (+ per-receipt diff), sealed tests | ✅ done |
| Error analysis round 1 | ✅ implemented and measured on the sealed tests: [Round 1 results](#round-1-results-2026-12-03) |
| Round 2 rules | ✅ measured once on the sealed tests (small gains, no field dropped): [Round 2](#round-2-results-2026-12-03) |
| Round 3: fiscal QR code, Russian receipts | ✅ measured once on the sealed tests: [Round 3](#round-3-results-2026-12-03-fiscal-qr-code-and-russian-receipts) |
| Round 4: hybrid arbitration, review routing, Russian totals / sellers / items | ✅ measured once on the sealed tests: [Round 4](#round-4-results-2026-12-03-hybrid-arbitration-review-routing-russian-rules) |
| VLM engines (PaddleOCR-VL-1.6, Xiaomi-OCR-0) + rules/VLM hybrid | ✅ measured on dev and sealed sets: [VLM engines](#vlm-engines) |
| Fine-tuning, FastAPI service, Gradio demo | ⏳ not started |

**Tests:** `uv run pytest` → 188 passing.

---

## Setup on a new machine

Everything big (datasets, model files, OCR cache, results) is **git-ignored** and must be
rebuilt. Plan for ~1 GB of downloads and ~20 minutes of OCR.

```bash
# 1. Code + Python 3.12 environment (uv pins every package in uv.lock)
git clone https://github.com/Nodir0705/doc-extract.git && cd doc-extract
curl -LsSf https://astral.sh/uv/install.sh | sh      # or: pip install uv
uv sync
uv run pytest -q                                      # expect: 188 passed

# 2. Datasets -> data/external/ (resumable; re-run if the network drops)
uv run python scripts/download_external.py uzbek cord cord-val sroie

# 3. Synthetic benchmark (deterministic: same seed = same images)
uv run python -m data_gen.generate --n 90 --out data/bench_synth --seed 123

# 4. OCR every dev image into results/ocr_cache/ in parallel (~10 min with 3 workers), then score.
#    RapidOCR downloads its ONNX models (~30 MB) on the first call.
uv run python -m eval.warm_cache --workers 3 --threads 2
uv run python -m eval.scoreboard --save baseline
```

**The Uzbek dataset changes upstream.** Its author added 5 receipts on 2026-11-30 (h15, h16,
r38, r39, r40). They were never used to write rules, so they are a small sealed test set,
`uzbek-fresh`; the Uzbek dev set stays the original 72 photos (`eval/run_field_eval.py`,
`UZBEK_FRESH`). If more receipts appear upstream, add them to that set, not to dev.

**Fonts for the synthetic generator.** `data_gen/render.py` needs one font that covers
Latin + Cyrillic: macOS uses Arial Unicode automatically; on Linux install `fonts-noto-cjk`;
anywhere else set `DOC_FONT=/path/to/font.ttf`.

**Check your setup matches.** The dev scoreboard at the head of branch `round1` (rounds 1-3 +
round 4 so far, measured on a Linux PC) should print approximately (±2 receipts from
different CPUs / ONNX builds; the synthetic set also depends on the font):

| Field | Uzbek (72) | SROIE dev (283) | CORD val (98) | Synthetic (90) | Russian dev (143) |
|---|---|---|---|---|---|
| Total | 98.6% | 94.3% | 96.9% | 97.8% | 93.0% |
| Date | 100.0% | 97.9% | — | 93.3% | 93.5% |
| VAT | 95.8% | — | 76.1% | 96.0% | — |
| Tax ID | 81.7% | — | — | 95.9% | 72.3% |
| Receipt number (fiscal) | 100.0% | — | — | — | — |
| Fiscal sign | 94.4% | — | — | — | — |
| Payment method | 97.0% | — | — | — | — |
| Shop legal name | 51.6% | 95.8% | — | 97.8% | 80.1% |
| Items F1 | 83.3% | — | 81.2% | 95.6% | 69.7% |

The Russian set needs `python scripts/download_external.py cdek` and
`python -m eval.warm_cache --sets cdek-val` (the QR stage needs no download: `zxing-cpp` is a
project dependency).

---

## How it works

```
photo ─► orient.py ─► PP-OCR (det v6 + rec v5 Cyrillic) ─► postprocess.py ─► layout.py ─► extract_rules.py ─► Receipt
         upright        RapidOCR / ONNX Runtime, CPU          mixed-alphabet      rows,        rules: total, date,     (Pydantic)
         page           (+ 180° re-read if the page            fix "Фaйз"          deskewed     VAT, IDs, items, ...
                        vote flipped it or rows look mirrored)
```

| Module | What it does |
|---|---|
| `schemas/documents.py` | The contract: `Receipt`, `LineItem`, `FiscalInfo`. Money is `Decimal`. |
| `schemas/checks.py` | Business checks (Σ items = total, VAT arithmetic, tax-ID length) → warnings |
| `schemas/normalize.py` | `parse_amount` ("20 500,00", "50.000", "20'350.00"), `parse_date` (day-first default) |
| `data_gen/` | Synthetic receipts: label first → render with word/line boxes → augment (perspective, shadow, blur, JPEG, 90/180/270°) |
| `loaders/` | Adapters: Uzbek fiscal receipts, CORD, SROIE → one `Sample` format |
| `engines/ppocr.py` | Classic OCR engine (settings documented with the measurements behind them) |
| `engines/orient.py` | Upright page: box shape (sideways) + angle-classifier vote (upside down) + a post-OCR mirrored-layout check |
| `engines/vlm.py` | Xiaomi-OCR-0 and PaddleOCR-VL-1.6 behind the same contracts (GPU, separate venv) |
| `engines/layout.py` | OCR boxes → rows, after removing the page tilt |
| `engines/extract_rules.py` | Rule-based field extraction (voted total, payment fallback, fiscal IDs, items…) |
| `engines/cache.py` | OCR disk cache keyed by engine name + engine source hash + image |
| `eval/` | Metrics, benchmarks, scoreboard (+ per-receipt diff), parallel OCR cache, failure dumps |

### Measured engine decisions (72 real Uzbek photos unless noted)

| Change | Effect | Decision |
|---|---|---|
| PP-OCRv5 **Cyrillic** recognizer instead of PP-OCRv6 | synthetic CER 1.6% vs 17.8% (v6 cannot output Cyrillic) | ✅ |
| Angle classifier on (measured without page orientation) | total read 71% → 99%; sideways photos 7% → 100% | ✅ superseded below |
| Re-read at 180° when rows look mirrored (amounts left of labels) | the page vote flipped 5 of 6 flipped CORD-val pages wrongly; +3 CORD totals, +1 Uzbek | ✅ |
| Per-crop classifier OFF once the page is upright, both orientations read when the vote flips | crops like "8000" were flipped to "0008" on upright pages; dev totals +11 receipts over 4 sets | ✅ |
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
| **Uzbek fresh (5 receipts: h15, h16, r38, r39, r40)** | **sealed test** | added upstream after the rules were written |
| Russian dev (cdek-ocr-ru val, 143 receipts) | dev (from round 3) | dataset author's split |
| **Russian test (cdek-ocr-ru test, 144 receipts)** | **sealed test** (from round 3) | dataset author's split |

Splitting SROIE by receipt id leaked: 508 of 711 receipts came from shops in both halves.
Known mild contaminations: CORD test was used while building its loader; SROIE date
formats shaped `parse_date`.

**Sealed test, before and after round 1.** Both columns were measured on the same Linux PC,
once each, with only aggregate numbers kept. "Before" is commit `3738a70`
(the rules of `ed0f12c`; the earlier Mac measurement gave the same 67 / 95 / 57 / 67 / 5 / 22%).
"After" is commit `3814e80`.

| Field | SROIE test (428) before → after | CORD test (95) before → after |
|---|---|---|
| Total | 66.6% → **80.6%** | 67.4% → **80.0%** |
| Date | 94.9% → 95.8% | — |
| Shop name | 57.2% → **74.1%** | — |
| VAT | — | 4.9% → **73.2%** (n=41) |
| Items F1 | — | 21.6% → **67.2%** |

Uzbek fresh, in receipts (too few for percentages), before → after: total 5/5 → 5/5, date
5/5 → 5/5, fiscal sign 3/5 → 5/5, receipt number 4/5 → 4/5, payment 4/5 → 4/5, shop name
4/4 → 4/4, VAT 3/4 → 3/4, tax ID 2/4 → 2/4, items F1 1.5/5 → 1.0/5.

The rules now generalize much better to unseen layouts, but the dev/test gap is still real:
SROIE total 91.9% on dev vs 80.6% on test, CORD 96.9% vs 80.0%. Dev numbers are optimistic
because every rule in round 1 was written from dev failures.

### Commands

```bash
uv run python -m eval.warm_cache --workers 3 --threads 2        # after an engine change: re-OCR dev in parallel
uv run python -m eval.scoreboard --compare baseline --diff      # deltas per dev set + every receipt that flipped
uv run python -m eval.scoreboard --save <name>                  # snapshot to compare later changes with
uv run python -m eval.dump_failures --data sroie --fields total date merchant_name   # dev failures only
uv run python -m eval.run_field_eval --data uzbek               # per-split table (also: sroie --split dev, cord-val, synth, cdek-val)
uv run python -m eval.run_text_eval --recs v6 cyrillic          # recognizer CER on synthetic
# VLMs: generate on a GPU in a separate venv (torch + transformers 5.17), score on the CPU:
<vlm-venv>/bin/python -m eval.run_vlm gen --model xiaomi --task kie4 --max-mp 2.5 --sets uzbek --vram-gb 3
<vlm-venv>/bin/python -m eval.run_vlm gen --model paddle --task spotting --max-mp 1.605632 --sets uzbek
uv run python -m eval.run_vlm score --model xiaomi --task kie4 --max-mp 2.5 --sets uzbek cord-val sroie-dev [--qr]
uv run python -m eval.run_vlm score ... --sets sroie-test cord uzbek-fresh --rules-ref 3814e80 [--combine]
# Sealed test, ONCE at the end of a round (aggregates only; delete per-receipt files after):
uv run python -m eval.warm_cache --sets sroie-test cord uzbek-fresh cdek
uv run python -m eval.run_field_eval --data sroie --split test
uv run python -m eval.run_field_eval --data cord
uv run python -m eval.run_field_eval --data uzbek-fresh
uv run python -m eval.run_field_eval --data cdek
```

---

## Round 1 results (2026-12-03)

The proposals in [docs/error-analysis-round1.md](docs/error-analysis-round1.md) were applied
one at a time on a work branch (`round1`), each measured on the dev scoreboard and kept only
if no dev set lost more than one receipt. Whole round, dev, start → end (receipts that flipped):

| Field | Uzbek (72) | SROIE dev (283) | CORD val (98) | Synthetic (90) |
|---|---|---|---|---|
| Total | 94.4 → 97.2% | 73.1 → 91.9% (+54 / −1) | 77.6 → 96.9% (+19) | 96.7 → 97.8% |
| Date | 95.8 → 97.2% | 97.2 → 97.9% | — | 93.3% |
| VAT | 78.9 → 94.4% (+11) | — | 6.5 → 73.9% (+31) | 96.0% |
| Receipt number | 69.4 → 93.1% (+17) | — | — | — |
| Fiscal sign | 81.9 → 93.1% (+8) | — | — | — |
| Payment | 98.5 → 97.0% (−1) | — | — | — |
| Shop name | 43.8 → 50.0% (+4) | 73.5 → 93.6% (+57) | — | 97.8% |
| Items F1 | 75.0 → 79.5% | — | 22.8 → 78.9% | 79.3 → 93.3% |

The sealed-test result of the round is in [the protocol section](#evaluation-protocol-dev--sealed-test).

**Kept** (one commit each, deltas in the commit messages): mirrored-layout re-read (U1);
per-crop classifier off + two-way orientation check (U4, second version); OCR-tolerant
dates (date P1); amount after the total keyword; non-total "total" lines, rounded total,
tendered − change; one-letter misreads of "total"; amount-token noise repair on the
extraction side (U2; `parse_amount` for labels unchanged); VAT keywords and OCR variants of
QQS (VAT P1), subtotal arithmetic (P2), zero-VAT receipts (P3), per-item VAT sums (P4);
legal-entity suffixes (merchant P1), document titles and photo background (P5), wrapped
names (P4); compact and two-line items, item region ends at Subtotal, clean money cells
(items P1-P4); fiscal-sign and receipt-number label variants and drifted values (ids 1-3);
masked card numbers are never amounts.

**Not kept or not done**, with the reason:
- POS-vendor logo "ERA" skipped as a shop name (merchant P2): 18 up, 23 down. The Uzbek labels
  use "ERA" as the name whenever no other brand line is printed; only one shop (Tinda, 15
  photos) prints one. The remaining Uzbek shop-name misses are mostly this label convention
  (legal name vs brand vs POS logo differs between receipts), not a rule gap.
- First version of U4 (classifier off, no two-way check): lost the 3 CORD pages U1 rescues.
- Folding every keyword through OCR confusions (U3): no dev receipt changed; only the narrow
  "total" one-edit match was kept.
- Date P2/P3 (glued dates, fuzzy month names): rejected by the review as single-receipt rules.
- ids-4/ids-5 (PINFL check-digit repair, fuzzy STIR): one shop each. U5 (row grouping) was
  not tried. Items P5(a) and VAT P5 were done later, in round 2.
- Unscored side effect checked: of 52 CORD-val receipts without a gold tax, 1 now gets a tax.

---

## Round 2 results (2026-12-03)

Started right after the round-1 sealed measurement, same protocol. Before its own sealed
measurement, round 2 was exposed to the sealed sets once: by a scoring bug, the first sealed
scores of "PaddleOCR-VL + rules" ran the PaddleOCR-VL text through the round-2 rules (aggregates
only; corrected below; no rule changed afterwards). Dev, round-1 end → round-2 end (receipts):

| Change | Dev effect |
|---|---|
| "Due", "To be paid", "Payable" are total words | SROIE total +5 / −1 (the label keeps the pre-rounding amount) |
| An integer glued to letters is not money ("6ST", "10CM") | SROIE total +1 |
| "26 .50" → 26.50 | SROIE total +2 |
| VAT rate consistency (proposal VAT P5): VAT = total × r / (100 + r) | VAT Uzbek +1, CORD +1 |
| Every subtotal word ends the item region ("SUBTTL") | CORD items F1 +0.9 pts |
| A printed "0" price is an item (CORD labels count zero-priced modifiers; this follows that labelling) | CORD items F1 +1.3 pts |
| Item lines: a unit before the quantity is not a name, name from the left cell (items P5a) | items F1 Uzbek +2.7, synthetic +2.2 pts |
| Shop name: suffix split over cells or alone on a row; boilerplate rows skipped | SROIE shop name +6 |

Net: SROIE total 91.9 → 94.3%, shop name 93.6 → 95.8%; VAT Uzbek 94.4 → 95.8%, CORD 73.9 →
76.1%; items F1 Uzbek 79.5 → 83.3%, CORD 78.9 → 81.2%, synthetic 93.3 → 95.6%.

Disclosure: before a guard was added, the VLM scoring script once printed a rules column for
the 5 uzbek-fresh receipts with round-2 rules; the numbers were identical to round 1.
`eval/run_vlm.py` now refuses sealed sets without `--rules-ref` (the frozen commit).

**Sealed test, round 1 → round 2**, measured once, on the same PC, with the same OCR cache (no
OCR-engine file changed between the two commits). Round 1 = commit `3814e80`, round 2 = commit
`0873a93`. The receipts that flipped are counted on the same receipts (exact McNemar p):

| Field | SROIE test (428) | CORD test (95) |
|---|---|---|
| Total | 80.6 → **81.1%** (3 fixed, 1 broken; p=0.63) | 80.0 → **82.1%** (2 fixed, 0 broken; p=0.50) |
| Date | 95.8 → 95.8% (no change) | — |
| Shop name | 74.1 → **75.2%** (5 fixed, 0 broken; p=0.06) | — |
| VAT | — | 73.2 → 73.2% (no change, n=41) |
| Items F1 | — | 67.2 → **71.6%** |

uzbek-fresh (5 receipts): no field changed. No sealed field dropped, but every gain is within
noise on its own. The dev gains carried over only partly: SROIE total +2.4 points on dev vs
+0.5 on test, shop name +2.2 vs +1.1; CORD items +2.3 vs +4.4.

The same sealed sitting with the round-2 rules in the VLM columns (`--rules-ref 0873a93
--combine`): PaddleOCR-VL + rules, total SROIE 83.2 → 83.4%, CORD 88.4 → 89.5%, CORD items
74.1 → 77.6%; rules + Xiaomi by evidence, total SROIE 84.6 → 84.6%, CORD 91.6 → 92.6%, CORD
items 80.5 → 83.8%. Xiaomi-OCR-0 alone does not use rules and is unchanged.

---

## Round 3 results (2026-12-03): fiscal QR code and Russian receipts

Started on 2026-12-03 right after the round-2 sealed measurement, same protocol. Closed the same
day with one sealed measurement (commit `c097064`, see the end of this section).

**Fresh Uzbek receipts from the web: none found by a limited search.** The search covered:
- dataset sites (Hugging Face, Kaggle, Roboflow Universe, Wikimedia Commons, GitHub), with no
  Uzbek receipt dataset found;
- text web search plus about 25 news, review and travel pages.

Image search was not available: programmatic image-search requests were blocked by this
session's permission checks, and the browser extension was not connected. The pages showed
mostly stock photos. The one real receipt found was cut off at the left edge and failed the
inclusion rule (a whole, legible fiscal receipt). So no test set was built, and uzbek-fresh
stays at 5 receipts.

**New: real Russian receipts.** [cdek-ocr-ru](https://huggingface.co/datasets/cdek-ocr/receipt-ocr-ru)
(MIT) has real photos labelled with seller, INN, date, total and items (no fiscal fields, VAT or
payment). Its val split (143 receipts) is now Russian dev and its test split (144) a new sealed
set. No rule had been written on Russian receipts, so it measures how the rules generalize.
Sealed baseline, measured once with the round-2 rules: total 87%, date 89%, INN 0%, seller 14%,
items F1 45%. Caveats:
- **Same shops:** 93 of the 129 test receipts with an INN share it with a dev receipt (one
  shop has 62 test receipts), so the full test mostly measures shops seen in dev. `cdek-new`
  (37 receipts) keeps only test shops never seen in dev, chosen from labels alone.
- **Label noise:** the labels are machine-assisted; some sellers are spelled with zeros for "ООО",
  and some years contradict the print. Treat p-values as indicative.

**Russian sealed test: rules vs Xiaomi-OCR-0**, measured once. Every rules column uses the
round-2 rules (commit `0873a93`, written before any Russian receipt was seen; no QR stage).
Xiaomi runs with the kie4 prompt at 2.5 MP. The dataset (April 2026) is older than both VLMs, so
it may be in their training data. p = exact McNemar, rules vs Xiaomi.

| Set | Field | Rules | Xiaomi-OCR-0 | p | Rules + Xiaomi fallback | Rules + Xiaomi by evidence |
|---|---|---|---|---|---|---|
| Russian test (144) | Total | 86.8% | **95.8%** | 0.011 | 86.8% | **95.8%** |
| | Date (n=140) | 88.6% | 59.3% | <0.001 | **91.4%** | **91.4%** |
| | INN (n=129) | 0.0% | **18.6%** | <0.001 | **18.6%** | **18.6%** |
| | Seller (n=139) | 13.7% | **28.8%** | 0.001 | 13.7% | 13.7% |
| | Items F1 | 44.5% | 55.2% | — | 50.3% | **60.1%** |
| New shops only (37) | Total | 89.2% | **97.3%** | 0.38 | 89.2% | **97.3%** |
| | Date (n=36) | 91.7% | 63.9% | 0.006 | **94.4%** | **94.4%** |
| | INN (n=34) | 0.0% | **23.5%** | 0.008 | **23.5%** | **23.5%** |
| | Seller (n=35) | 20.0% | 25.7% | 0.73 | 20.0% | 20.0% |
| | Items F1 | 48.7% | 45.9% | — | 48.7% | **55.4%** |

What this shows:
- **Evidence hybrid:** on Russian receipts it is the best total system, and on the full test
  also the best on dates and items. Its settings were frozen on Uzbek and English dev before
  this measurement.
- **Xiaomi's dates fail on two-digit years.** This was checked afterwards on Russian dev, where
  failures may be inspected. Xiaomi ignores "copy dates exactly as printed", writes ISO
  dates and gets the year of "dd.mm.yy" wrong ("18.10.25" becomes "2015-10-18"). 36 of its
  60 dev misses have the right day and month but another year. The rules-first hybrid avoids
  this.
- **Round-3 rules are not in this table.** They were written on Russian dev; their sealed result
  is at the end of this section.

**What production systems do** (survey with sources: [docs/research-2026-12-03.md](docs/research-2026-12-03.md)):
- Uzbek receipt apps read the fiscal QR code instead of the printed text.
- Commercial receipt APIs return a per-field confidence and send low scores to human review.
- They match the merchant against a vendor database.
- LMDX-style extraction keeps a model's value only if it appears in the OCR text.

Changes, one commit each (dev receipts that flipped):

| Change | Dev effect |
|---|---|
| **Fiscal QR code** (`engines/fiscal_qr.py`): zxing-cpp decodes the `ofd.soliq.uz/check?t=&r=&c=&s=` link (fiscal module, receipt number, date-time, fiscal sign); decoded fields replace the printed-text reading | Uzbek: 32 of 72 photos decode, all 32 agree with the labels. Receipt number 93.1 → **100%** (+5), date 97.2 → **100%** (+2), fiscal sign 93.1 → 94.4% (+1) |
| Russian INN: 10 or 12 digits with correct check digits; OCR's "MHH" for "ИНН" is a label | Russian INN 0 → 39.2% (+51); synthetic tax ID 91.8 → 95.9% (+3) |
| More OCR forms of the INN label ("HHH", "WHH", ...); an INN printed with a space | Russian INN 39.2 → **72.3%** (+43 / −0) |
| Items: "price*qty=total" split over cells is read over the whole row; the name printed before it on the same line (without "НДС 5%") is the item name | Russian items F1 51.7 → **59.1%** (13 better, 0 worse) |
| Russian legal forms (АО, ПАО, ЗАО, ...; "000" read for "ООО"); a seller printed below the register header | Russian seller 18.4 → 78.7% (+87 / −2); Uzbek shop name +1 |
| "17.10.25_11:21": an underscore between date and time | Russian date 92.0 → 93.5% (+2) |
| Dot leaders before an amount ("ИТОГ: ..39.99"); "НТОГ" read for "ИТОГ" | Russian total 81.1 → 88.8% (+13 / −2), items F1 45.6 → 51.7% |

No other dev set changed. Tried and dropped:
- "баланс" (a loyalty-points date) as a non-sale date word: 0 fixed, 2 broken.
- OpenCV's WeChat QR detector: 35 of 72 decoded, vs 32 for zxing, at 5 s vs 0.1 s per photo.
- QR fallbacks on the 40 undecoded photos (page halves enlarged 1.5x, 2x upscale, sharpening,
  tiles, inverted/fixed-threshold binarizers): at most 2 more decodes, and no scored field changed.

**Russian dev: round-3 rules vs Xiaomi-OCR-0** (in-sample for the rules, so not a fair test):

| Field | Rules | Xiaomi-OCR-0 | Rules + Xiaomi by evidence |
|---|---|---|---|
| Total | 88.8% | 94.4% | 92.3% |
| Date | 93.5% | 56.5% | 94.9% |
| INN | 72.3% | 26.2% | 77.7% |
| Seller | 78.7% | 34.8% | 78.7% |
| Items F1 | 59.1% | 61.4% | 65.9% |

"Ties keep the rules" costs the hybrid on totals here, as on the English sealed sets.

**QR code + VLM, Uzbek dev** (`run_vlm score --qr`):
- With the QR fields, Xiaomi-OCR-0's receipt number rises from 29.2 to 58.3% and its fiscal sign from 65.3 to 80.6%.
- The evidence hybrid reaches 100% on total, date and receipt number, and 94.4% on fiscal sign.
- The QR link carries no total, VAT, tax ID or items. Uzbek apps fetch those from the soliq.uz check page. This project stays offline and sends no receipt data anywhere.

**Sealed test, round 2 → round 3**, measured once. Round 2 = commit `0873a93`; round 3 =
commit `c097064` plus the QR stage. Same OCR cache (no OCR-engine file changed). Receipts
fixed / broken by the change are paired on the same receipts (exact McNemar p):

| Set | Field | Round 2 → round 3 |
|---|---|---|
| SROIE test (428), CORD test (95) | every field | no receipt changed |
| uzbek-fresh (5) | receipt number | 4/5 → **5/5** (the QR code) |
| | tax ID | 2/4 → **3/4** |
| | other fields | unchanged |
| Russian test (144) | Total | 86.8 → **93.8%** (11 fixed, 1 broken; p=0.006) |
| | Date | 88.6 → 89.3% (1 fixed) |
| | INN | 0.0 → **72.1%** (93 fixed) |
| | Seller | 13.7 → **68.3%** (76 fixed) |
| | Items F1 | 44.5 → 53.8% |
| Russian new shops (37) | Total | 89.2 → 94.6% (2 fixed) |
| | Date | 91.7 → 91.7% |
| | INN | 0.0 → **70.6%** (24 fixed) |
| | Seller | 20.0 → **48.6%** (10 fixed; p=0.002) |
| | Items F1 | 48.7 → 50.4% |

The Russian rules carry over to new shops for INN (70.6% vs 72.3% on dev) and totals, much less
for the seller (48.6% vs 78.7% on dev: most dev and test receipts come from a few shops) and
hardly for items.

The same sitting with the round-3 rules + QR in every column (`--rules-ref c097064 --combine
--qr`, Xiaomi-OCR-0 with the QR fields):

| Set | Field | Rules | Xiaomi-OCR-0 | Rules + Xiaomi by evidence |
|---|---|---|---|---|
| Russian test (144) | Total | 93.8% | 95.8% | **97.2%** |
| | Date / INN | 89.3% / 72.1% | 59.3% / 18.6% | **92.1% / 75.2%** |
| | Seller / items F1 | **68.3%** / 53.8% | 28.8% / 55.2% | **68.3% / 58.5%** |
| Russian new shops (37) | Total | 94.6% | **97.3%** | **97.3%** |
| | Date / INN | 91.7% / 70.6% | 63.9% / 23.5% | **94.4% / 73.5%** |
| | Seller / items F1 | **48.6%** / 50.4% | 25.7% / 45.9% | **48.6% / 55.9%** |
| uzbek-fresh (5) | receipt no. / fiscal sign | 5/5, 5/5 | 5/5, 5/5 | 5/5, 5/5 |
| | tax ID / shop | 3/4, 4/4 | 2/4, 2/4 | **4/4**, 4/4 |
| | items F1 | 1.0/5 | 2.0/5 | 2.0/5 |

With the QR code, the Uzbek fiscal fields no longer separate the engines on uzbek-fresh. The
evidence hybrid is the best Russian system on every field except a tie on the seller.
SROIE and CORD are unchanged from round 2 (no rule change reached them).

---

## Round 4 results (2026-12-03): hybrid arbitration, review routing, Russian rules

Started right after the round-3 sealed measurement, same protocol. Closed the same day with one
sealed measurement (commit `1fe51d8`, end of this section).

| Change (one commit each) | Dev effect |
|---|---|
| Hybrid totals: a total printed on two rows gets one more point of evidence (the total is repeated on the payment line); totals within 1% of each other keep the rules (rounding) | hybrid total, Russian 92.3 → **95.8%** (+5); Uzbek, SROIE dev, CORD val unchanged |
| Hybrid items: when neither list adds up to the total, the list that misses it by less | hybrid items F1, CORD val 88.3 → 90.5%, Russian 65.9 → 66.8%; Uzbek unchanged |
| A total before discount ("ИТОГО БЕЗ СКИДКИ"), numbers inside a date, numbers after "№" are not totals | Russian total 88.8 → 90.9% (+3) |
| Without change, the amount paid (card + cash) checks the voted total; it wins when printed on more rows or the items add up to it | Russian total 90.9 → **93.0%** (+3), Uzbek total 97.2 → **98.6%** (+1) |
| The bank of a card slip and the fiscal data operator ("ОФД") are not the seller; "ОНЛАЙН-КАССА", "АТОЛ" are not the brand | Russian seller 78.7 → 80.1% (+2) |
| Russian item names: a name cell left of "price*qty=total" on the same row; "НДС" read as "HAC", "ТОВАР", "ПРИХОД" are no names | Russian items F1 59.6 → **69.7%** (32 better, 2 worse) |
| Indonesian tax words "PB1" (restaurant tax), "Pajak", "PPN" are VAT keywords | CORD val VAT 76.1 → **82.6%** (+4 / −1) |
| **Review routing** (`hybrid.confidence`, `needs_review`): a field is high-confidence when the QR code gave it, rules and VLM agree (dates: same day and month), the total's printed evidence is strong, or a Russian INN passes its check digits; a receipt is auto-accepted when total and date are high | auto-accepted / wrong among them: Uzbek 71/72, 0; SROIE dev 262/283, 4; CORD val 92/98, 0; Russian 109/143, 2 |
| A third reading (PaddleOCR-VL text + the same rules) breaks ties of total evidence by agreeing with the VLM | hybrid total, CORD val 98.0 → 99.0%, Russian 95.8 → 96.5%; Uzbek, SROIE dev unchanged |

No other dev set changed. Tried and dropped:
- Ties to the VLM: Russian +8 receipts, but SROIE dev −2 and Uzbek −1.
- The VLM's item list whenever it adds up: Uzbek −1.7 points.
- Abbreviating spelled-out legal forms ("ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ" → "ООО"): 3
  labels keep them as printed.
- Month-first dates on receipts with "$" (the synthetic English receipts use US dates):
  synthetic +1, but Uzbek −1 and SROIE −2, because some of those receipts print "$" too.
- A parser for column tables ("name | price | VAT | qty | total"): only 8 of 143 Russian dev
  receipts use one, so it was not written.
- A plain 3-way majority vote (rules, Xiaomi, PaddleOCR-VL + rules): SROIE dev +2, CORD +2, but
  Uzbek −1 and Russian −1; the tie-break above keeps the gains without the losses.

On SROIE dev, PaddleOCR-VL text + rules is the best single reader of totals (274/283, vs 267
for PP-OCR + rules and 265 for Xiaomi).

Not fixable by rules: all 4 remaining Uzbek fiscal-sign misses have digits the OCR misread,
on photos whose QR code does not decode.

Not fixable by rules: 9 of the 11 Uzbek tax-ID misses have digits the OCR misread ("/" or "."
for a digit), and Uzbek IDs have no known check digit to repair them.

Dev, rules / Xiaomi-OCR-0 / rules + Xiaomi by evidence (before the PaddleOCR-VL tie-break; in-sample
for the rules and the hybrid):

| Field | Uzbek (72) | SROIE dev (283) | CORD val (98) | Russian dev (143) |
|---|---|---|---|---|
| Total | 98.6 / 97.2 / **100%** | 94.3 / 93.6 / **97.5%** | 96.9 / 100 / 98.0% | 93.0 / 94.4 / **95.8%** |
| Date | 100 / 98.6 / 100% | 97.9 / 98.6 / 98.9% | — | 93.5 / 56.5 / 94.9% |
| Items F1 | 83.3 / 58.5 / 84.9% | — | 81.2 / 91.6 / 90.5% | 69.7 / 61.4 / **75.8%** |

**Sealed test, round 3 → round 4**, measured once (round 4 = commit `1fe51d8`; same OCR cache).
Rules + QR stage, receipts fixed / broken on the same receipts:

| Set | Field | Round 3 → round 4 |
|---|---|---|
| SROIE test (428) | every field | no receipt changed |
| CORD test (95) | Total | 82.1 → **84.2%** (2 fixed, 0 broken) |
| | VAT (n=41) | 73.2 → **78.0%** (4 fixed, 2 broken) |
| | Items F1 | 71.6 → 71.8% |
| uzbek-fresh (5) | items F1 | 1.0/5 → 2.0/5; every other field unchanged |
| Russian test (144) | Total | 93.8 → **95.1%** (2 fixed) |
| | Items F1 | 53.8 → **65.1%** |
| | Date, INN, seller | unchanged |
| Russian new shops (37) | Total | 94.6 → **100%** (2 fixed) |
| | Items F1 | 50.4 → 54.5% |

The hybrid in the same sitting (`--rules-ref 1fe51d8 --combine --qr --tiebreak paddle`; the
Russian sets have no PaddleOCR-VL outputs, so no tie-break there):

| Set | Field | Rules | Xiaomi-OCR-0 | Hybrid, round 3 → round 4 | Auto-accepted (wrong among them) |
|---|---|---|---|---|---|
| SROIE test (428) | Total | 81.1% | **90.7%** | 84.6 → 84.3% | 390/428 (**55**) |
| CORD test (95) | Total | 84.2% | **97.9%** | 92.6 → 93.7% | 74/95 (0) |
| | VAT / items F1 | 78.0% / 71.8% | 61.0% / 84.8% | 82.9 → **90.2%** / 83.8 → **86.8%** | |
| Russian test (144) | Total | 95.1% | 95.8% | 97.2 → **97.9%** | 116/144 (5) |
| | Items F1 | 65.1% | 55.2% | 58.5 → **68.7%** | |
| Russian new shops (37) | Total | **100%** | 97.3% | 97.3 → **100%** | 31/37 (1) |
| uzbek-fresh (5) | all fields | as round 3 | | | 5/5 (0) |

What it shows:
- **CORD and Russian gain on the sealed sets.** The Russian rules and the new hybrid
  arbitration carry over: Russian total 97.9% and CORD VAT 90.2% are the best so far.
- **SROIE is the exception.** Its total lost one receipt, and Xiaomi alone is still clearly
  better there (90.7%).
- **Review routing does not transfer to SROIE test.** It auto-accepts 91% with 55 wrong
  totals or dates, against 4 on SROIE dev. On CORD, Russian and uzbek-fresh it holds (0-5
  wrong). A likely cause, not checked on the sealed set: on unseen SROIE layouts the rules'
  wrong total can still have strong printed evidence (e.g. a pre-tax subtotal that the items
  add up to). Until that is fixed, routing should not be trusted on new English layouts.

---

## VLM engines

Both models are about 0.9B parameters and Apache-2.0. They run with `transformers` 5.17 on a GPU in
a separate venv (torch is not a project dependency): `engines/vlm.py`, `eval/run_vlm.py`.

- **Xiaomi-OCR-0** reads the receipt straight into JSON with its key-information prompt and our
  fields as the schema. **PaddleOCR-VL-1.6** has no free-form prompt; its `Spotting:` lines
  (text + 8 `<|LOC_n|>` corner tokens) go through the same `layout.py` + `extract_rules.py` as PP-OCR.
- Every engine reads the same page: the photo turned upright by the PP-OCR orientation step.
- Contamination: the Xiaomi-OCR-0 card uses a SROIE receipt as its extraction example and CORD
  is a common training set, so their SROIE/CORD scores may be inflated. The Uzbek receipts
  were published in November 2026, after both models (2026-05-28, 2026-09-30).

Settings were chosen on **Uzbek dev only**; no setting was chosen from a sealed score:

| Setting | Finding on dev | Decision |
|---|---|---|
| Input resolution | at 1 MP both models read "2026" as "2016"; Xiaomi dates 5/12 → 12/12 at 2.5 MP (12 photos) | Xiaomi 2.5 MP, PaddleOCR-VL 1.6 MP (its documented spotting maximum) |
| Xiaomi prompt v1 (field names only) | tax ID 3%, receipt number 1%, fiscal sign 6% on 72 photos: the 14-digit JSHSHR went into `receipt_number` | replaced |
| v2 (hints as values) | the model copied the hints back ("cash or card") | dropped |
| v3 (label names in the keys, empty values, cash/card amounts) | on 12 photos: tax ID 6 vs 1, fiscal sign 6 vs 0 | kept in v4 |
| PaddleOCR-VL `use_cache` | ships `false`: 372 s instead of 12 s per receipt | `use_cache=True` |
| Token cap 2048 | 7/72 Xiaomi outputs unparseable (the item list ran into the cap before the total), 13/72 PaddleOCR-VL cut off | cap 4096, item list last in the schema (**v4**), cut-off JSON parsed |
| PaddleOCR-VL greedy loops | 13/72 photos loop ("n1n1n1…", one line 683 times) | `no_repeat_ngram_size=30` for spotting |

**Uzbek dev (72 photos)**, final settings, current rules (round 1 + round 2). Not a clean test
for anyone: the rules were written on these photos and the Xiaomi prompt/resolution were
chosen on them. p = exact McNemar on the paired receipts (indicative only: 72 photos of 51
receipts are not independent).

| Field | PP-OCR + rules | Xiaomi-OCR-0 (JSON) | p | PaddleOCR-VL + rules | p | rules + Xiaomi where rules found nothing |
|---|---|---|---|---|---|---|
| Total | 97.2% | 97.2% | 1.0 | 95.8% | 1.0 | 97.2% |
| Date | 97.2% | 95.8% | 1.0 | 84.7% | 0.004 | 97.2% |
| VAT | 95.8% | 84.5% | 0.008 | 87.3% | 0.031 | 95.8% |
| Tax ID | 81.7% | 83.3% | 1.0 | 65.0% | 0.013 | 83.3% |
| Receipt number (fiscal) | 93.1% | 29.2% | <0.001 | 73.6% | 0.001 | 93.1% |
| Fiscal sign | 93.1% | 65.3% | <0.001 | 77.8% | 0.007 | 94.4% |
| Payment | 97.0% | 89.4% | 0.13 | 97.0% | 1.0 | 97.0% |
| Shop name | 50.0% | 53.1% | 0.80 | 43.8% | 0.13 | 50.0% |
| Items F1 | 83.3% | 58.5% | — | 62.4% | — | 83.3% |

The PaddleOCR-VL column is not a pure OCR comparison: the rules were written around PP-OCR's
cells (how it splits a row into boxes), and another reader splits rows differently.

With the first prompt at 1 MP and a 2048-token cap the same model scored 86-89% on total and
3% on tax ID. The prompt (label names in the keys) fixed most of the tax ID; resolution and
the token cap fixed the dates and totals. Xiaomi-OCR-0 reads totals,
dates, tax IDs and shop names as well as the tuned rules, but it does not know the Uzbek
fiscal conventions (it returns the shop's counter or the 14-digit PINFL as the receipt
number, and confuses the fiscal module ID with the fiscal sign). It also tends to copy the
total into both the cash and the card field; that is read as a card payment unless the two
amounts add up to the total.

Speed on the shared PC: PP-OCR 4-6 s per photo on 2 CPU threads (1.2 s on an M2 with all
cores); Xiaomi-OCR-0 about 9 s and PaddleOCR-VL about 18 s per photo on a shared RTX 4070 Ti
SUPER, without the optimized `causal_conv1d` / `flash-linear-attention` kernels.

**Sealed sets**, final settings, frozen round-1 rules (commit `3814e80`) in every column that
uses rules. SROIE and CORD may be in the VLMs' training data; uzbek-fresh is only 5 receipts.
p = exact McNemar, indicative only (SROIE repeats some receipts). Honest bookkeeping:
uzbek-fresh was also scored for intermediate VLM settings, the CORD-test outputs of an
intermediate prompt were counted for truncation, and the evidence hybrid was written after the
sealed numbers of Xiaomi alone and of the fallback had been seen; only its two settings were
chosen on dev.

| Set | Field | PP-OCR + rules | Xiaomi-OCR-0 (JSON) | PaddleOCR-VL + rules | rules + Xiaomi fallback | rules + Xiaomi by evidence |
|---|---|---|---|---|---|---|
| CORD test (95) | Total | 80.0% | **97.9%** (p<0.001) | 88.4% (p=0.057) | 83.2% | 91.6% |
| | VAT (n=41) | 73.2% | 61.0% (p=0.30) | 75.6% (p=1.0) | **82.9%** | **82.9%** |
| | Items F1 | 67.2% | **84.8%** | 74.1% | 74.7% | 80.5% |
| SROIE test (428) | Total | 80.6% | **90.7%** (p<0.001) | 83.2% (p=0.027) | 81.3% | 84.6% |
| | Date | 95.8% | **98.8%** (p=0.004) | 97.2% (p=0.26) | 97.9% | 97.9% |
| | Shop name | 74.1% | 79.2% (p=0.09) | 76.2% (p=0.078) | 74.1% | 74.1% |
| uzbek-fresh (5) | total / date | 5/5, 5/5 | 5/5, 5/5 | 4/5, 5/5 | 5/5, 5/5 | 5/5, 5/5 |
| | VAT / tax ID | 3/4, 2/4 | 2/4, 2/4 | 3/4, 2/4 | 3/4, **4/4** | 3/4, **4/4** |
| | receipt no. / fiscal sign | 4/5, 5/5 | 1/5, 4/5 | 4/5, 4/5 | 4/5, 5/5 | 4/5, 5/5 |
| | payment / shop | 4/5, 4/4 | 4/5, 2/4 | 4/5, 4/4 | 4/5, 4/4 | 4/5, 4/4 |
| | items F1 | 1.0/5 | 2.0/5 | 1.0/5 | 1.0/5 | 2.0/5 |

"By evidence" is `engines/hybrid.py`: rules first, VLM for missing fields, and when the two
totals differ the one the printed receipt supports (tendered − change, printed somewhere, an
item list adds up) wins; ties keep the rules. Its settings were frozen on dev (Uzbek, CORD
validation, SROIE dev: totals 100 / 98.0 / 97.5% vs rules 97.2 / 96.9 / 94.3% and Xiaomi
97.2 / 100 / 93.6%) before its single sealed measurement.

### What the comparison says

- **Unseen English layouts (SROIE, CORD test): the 0.9B Xiaomi-OCR-0 beats the tuned rules**
  on total (90.7 vs 80.6%, 97.9 vs 80.0%), date and items, but not on CORD VAT. Both sets may
  be in its training data, so this is an upper bound for the VLM.
- **Uzbek (dev, in-sample for the rules):** the VLM matches the rules on total, date, tax ID
  and shop name, but not on the Uzbek fiscal fields (receipt number 29%, fiscal sign 65%) or
  VAT. The evidence-based hybrid is the best Uzbek system on dev (total 100%) and keeps every
  fiscal field of the rules.
- **The hybrid's "ties keep the rules" was right on Uzbek and SROIE dev but cost it on the
  sealed English sets** (84.6% vs the VLM's 90.7% on SROIE). Which policy is right for Uzbek
  can only be settled on fresh Uzbek receipts.
- **A better reader helps the same rules on SROIE/CORD** (PaddleOCR-VL + the same round-1
  rules: +2.6 and +8.4 points on total) **but not on Uzbek**, where the rules depend on
  PP-OCR's cells.
- **Setup mattered as much as the model:** input resolution, the token cap and the order of
  the JSON keys moved Xiaomi's Uzbek dev total from 86% to 97%; putting the label names in the
  schema keys moved its tax ID from 3% to 83%.

(The anti-loop regeneration changed no uzbek-fresh output.)

---

## What to do next

In priority order. Keep the protocol: one change at a time, measure with the scoreboard,
keep it only if dev improves and no dev set regresses by more than one receipt.

1. **Collect 15-20 fresh Uzbek receipts** (mask names, card numbers, personal IDs). A limited
   web search found none (round 3). Two ways forward:
   - connect the Chrome extension, so image search (Yandex, Google) can be tried;
   - ask people in Uzbekistan for photos: any shop, whole receipt in frame, QR code visible.

   The 5 uzbek-fresh receipts are far too few to rank the engines on Uzbek, the question
   this project asks.
2. **Use the better reader for English:** on SROIE dev, PaddleOCR-VL text + rules reads
   totals best (274/283). Try it as the rules' input for English receipts, or as a full third
   vote there. That needs PaddleOCR-VL outputs for the Russian sets too.
3. **Russian dev:**
   - INN (36 misses left, 25 of them with digits the OCR misread);
   - items F1 (70%): column tables, prices on a separate "СТОИМОСТЬ" row.
4. **QR decode rate** (32 of 72 Uzbek photos): simple crops and upscaling add at most 2; the
   rest probably needs a QR-finder model or sharper photos.
5. **Review routing on English layouts:** make "high confidence" require agreement between
   two readers (not printed evidence alone) and re-check on SROIE dev, where it held, against
   the next sealed measurement.
6. **Hybrid:**
   - Tie policy on Uzbek, once fresh receipts exist.
   - Keep a VLM value only if the OCR text contains it (LMDX-style grounding).
7. VLM speed (`causal_conv1d` / `flash-linear-attention`, or vLLM); fine-tune a small VLM on
   synthetic + real data; FastAPI service + Gradio demo.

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
| [cdek-ocr-ru](https://huggingface.co/datasets/cdek-ocr/receipt-ocr-ru) | ru | 143 val + 144 test used (999 in all) | MIT; seller names include private persons: never copy values into code or docs |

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
