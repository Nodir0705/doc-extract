"""Run an OCR vision-language model over dev or sealed sets and score it like the rules.

    # 1. generate on the GPU, in the VLM venv (torch + transformers): fills results/vlm_cache/
    ~/dx-vlm/.venv/bin/python -m eval.run_vlm gen --model xiaomi --task kie --sets uzbek-fresh uzbek
    # 2. score on the CPU, in the project venv: reads the cache only, prints rules vs VLM
    uv run python -m eval.run_vlm score --model xiaomi --task kie --sets uzbek-fresh uzbek

Tasks: xiaomi kie (JSON straight to Receipt) | xiaomi text, paddle spotting, paddle ocr (text -> our
layout + rules). Every engine reads the same upright page: the VLM gets the photo turned by the
rotation the PP-OCR engine chose (taken from the OCR cache, so the OCR cache must be warm).
Sealed sets (sroie-test, cord, uzbek-fresh) print aggregates only; nothing per receipt is saved.
"""

import argparse
import json
import time
from collections import defaultdict
from pathlib import Path

from engines.cache import cached_read
from eval.run_field_eval import samples

SETS = {"uzbek": ("uzbek", None), "uzbek-fresh": ("uzbek-fresh", None), "cord-val": ("cord-val", None),
        "cord": ("cord", None), "sroie-dev": ("sroie", "dev"), "sroie-test": ("sroie", "test"),
        "synth": ("synth", None), "cdek-val": ("cdek-val", None), "cdek": ("cdek", None),
        "cdek-new": ("cdek-new", None)}
SEALED = {"uzbek-fresh", "cord", "sroie-test", "cdek", "cdek-new"}
FIELDS = ["total", "date", "vat", "tax_id", "receipt_number", "fiscal_sign", "payment", "merchant_name", "items_f1"]


def images(set_name: str):
    name, split = SETS[set_name]
    for image, gold, group, rid in samples(name):
        if split and group != split:
            continue
        yield Path(image), gold, rid


def _ppocr():
    from engines.ppocr import PPOCREngine
    return PPOCREngine(auto_orient=True)


def gen(args) -> None:
    from engines.vlm import MODELS
    model = MODELS[args.model](vram_fraction=args.vram_gb / 16, max_pixels=int(args.max_mp * 1e6))
    engine = _ppocr()
    for s in args.sets:
        todo = list(images(s))
        t0 = time.perf_counter()
        failed = 0
        for n, (image, _, _) in enumerate(todo, 1):
            try:
                model.run(args.task, image, cached_read(engine, image).rotation)
            except Exception as e:                      # one bad image (OOM, odd output) must not stop a long run
                failed += 1
                print(f"  FAILED {image.name}: {type(e).__name__}: {str(e)[:200]}", flush=True)
                model.torch.cuda.empty_cache()
            if n % 10 == 0 or n == len(todo):
                print(f"[{args.model} {args.task} {s}] {n}/{len(todo)}  {time.perf_counter() - t0:.0f} s"
                      f"  failed {failed}", flush=True)


def to_receipt(task: str, raw: str, extract=None):
    """Receipt from raw VLM output. Text tasks go through the rules: pass the SAME extract() the
    rules column uses (the frozen one for sealed sets), never silently the current rules."""
    from engines.vlm import kie_to_receipt, spotting_to_lines, text_to_lines
    if task.startswith("kie"):
        return kie_to_receipt(raw)
    if extract is None:
        from engines.extract_rules import extract
    return extract(spotting_to_lines(raw) if task == "spotting" else text_to_lines(raw))


def _rules_module(ref: str | None):
    """The current rules module, or the rules at a git commit. Sealed sets must be scored with
    the FROZEN rules of their last measurement, never with rules of a round in progress."""
    if not ref:
        import engines.extract_rules as mod
        return mod
    import subprocess
    import types
    src = subprocess.run(["git", "show", f"{ref}:engines/extract_rules.py"], capture_output=True, text=True,
                         check=True).stdout
    mod = types.ModuleType(f"extract_rules_{ref}")
    mod.__file__ = f"<{ref}:engines/extract_rules.py>"
    exec(compile(src, mod.__file__, "exec"), mod.__dict__)
    return mod


def _rules_at(ref: str | None):
    return _rules_module(ref).extract


def score(args) -> None:
    from engines.vlm import MODELS, cache_path, fill_missing
    from eval.field_metrics import compare
    if set(args.sets) & SEALED and not args.rules_ref:
        raise SystemExit("sealed sets need --rules-ref <commit of the last sealed measurement of the rules>")
    rm = _rules_module(args.rules_ref)
    extract = rm.extract
    from engines.hybrid import combine, confidence, needs_review
    cls = MODELS[args.model]
    engine = _ppocr()
    for s in args.sets:
        sums = {k: defaultdict(float) for k in ("rules", "vlm", "hybrid", "combine")}
        counts, missing, latency, per = defaultdict(int), 0, [], []
        only = {"rules": defaultdict(int), "vlm": defaultdict(int)}      # paired: right for one engine only
        conf_n, conf_ok, auto, auto_wrong = defaultdict(int), defaultdict(float), 0, 0  # review routing (combine)
        n_third = 0
        for image, gold, rid in images(s):
            ocr = cached_read(engine, image)
            path = cache_path(cls.name, cls.model_id, args.task, image, ocr.rotation, int(args.max_mp * 1e6))
            if not path.exists():
                missing += 1
                continue
            d = json.loads(path.read_text(encoding="utf-8"))
            latency.append(d["latency_ms"])
            pred = to_receipt(args.task, d["raw"], extract)
            rules = extract(ocr.lines)
            q = None
            if args.qr:                                  # round 3: fiscal fields from the QR code, every column
                from engines import fiscal_qr
                q = fiscal_qr.cached_decode(image)
                pred, rules = fiscal_qr.apply(pred, q), fiscal_qr.apply(rules, q)
            sr, sv, sh = compare(rules, gold), compare(pred, gold), compare(fill_missing(rules, pred), gold)
            # the combined system is scored on a sealed set only on request (--combine), once its
            # design is frozen on dev; otherwise its column stays empty there
            show_combine = s not in SEALED or args.combine
            third = None
            if args.tiebreak and show_combine:           # round 4: PaddleOCR-VL text + rules breaks total ties
                P = MODELS["paddle"]
                tp = cache_path(P.name, P.model_id, "spotting", image, ocr.rotation, 1605632)
                if tp.exists():
                    third = to_receipt("spotting", json.loads(tp.read_text(encoding="utf-8"))["raw"], extract)
                    n_third += 1
            comb = combine(rules, pred, ocr.lines, rm, third) if show_combine else None
            sc = compare(comb, gold) if comb is not None else {}
            if comb is not None:                         # round 4: which answers would go to a person?
                conf = confidence(rules, pred, comb, ocr.lines, rm, q)
                for f, high in conf.items():
                    if f in sc:
                        conf_n[(f, high)] += 1
                        conf_ok[(f, high)] += sc[f]
                if not needs_review(conf):
                    auto += 1
                    auto_wrong += sc.get("total", 1) < 1 or sc.get("date", 1) < 1
            for f in sv:
                sums["rules"][f] += sr[f]
                sums["vlm"][f] += sv[f]
                sums["hybrid"][f] += sh[f]
                sums["combine"][f] += sc.get(f, 0)
                counts[f] += 1
                if f != "items_f1" and sr[f] != sv[f]:
                    only["rules" if sr[f] > sv[f] else "vlm"][f] += 1
            if s not in SEALED:
                per.append({"image": str(image), "receipt_id": rid, "vlm": pred.model_dump(mode="json"),
                            "gold": gold.model_dump(mode="json")})
        done = len(latency)
        print(f"[{s}] {cls.name} {args.task}: {done} scored, {missing} not generated yet, "
              f"{sum(latency) / max(1, done) / 1000:.1f} s/receipt")
        print(f"    {'field':<15} {'n':>4} {'rules':>7} {'VLM':>7} {'fallback':>9} {'combine':>8}"
              f"   only-rules only-VLM  McNemar p")
        for f in FIELDS:
            if counts[f]:
                n = counts[f]
                r, v, h, c = (sums[k][f] / n for k in ("rules", "vlm", "hybrid", "combine"))
                cs = f"{c:8.1%}" if (s not in SEALED or args.combine) else f"{'-':>8}"
                line = f"    {f:<15} {n:4d} {r:7.1%} {v:7.1%} {h:9.1%} {cs}"
                if f != "items_f1":
                    b, c = only["rules"][f], only["vlm"][f]
                    line += f"   {b:10d} {c:8d}  {mcnemar(b, c):9.3f}"
                print(line)
        if args.tiebreak:
            print(f"    combine with a PaddleOCR-VL tie-break: available for {n_third}/{done} receipts")
        if auto or conf_n:
            print(f"    review routing (combine): auto-accepted {auto}/{done} ({auto / max(1, done):.0%}), "
                  f"total or date wrong among them {auto_wrong}")
            parts = []
            for f in ("total", "date", "tax_id", "receipt_number", "fiscal_sign", "merchant_name"):
                hi, lo = conf_n[(f, True)], conf_n[(f, False)]
                if hi + lo:
                    parts.append(f"{f} high {hi}/{hi + lo} ({conf_ok[(f, True)] / max(1, hi):.0%} right), "
                                 f"low {lo} ({conf_ok[(f, False)] / max(1, lo):.0%} right)")
            print("    field confidence: " + "; ".join(parts))
        if per and args.dump:
            out = Path(f"results/vlm_{cls.name}_{args.task}_{s}.json")
            out.write_text(json.dumps(per, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
            print(f"    per-receipt (dev only): {out}")


def mcnemar(b: int, c: int) -> float:
    """Exact two-sided McNemar test on the discordant pairs (b: only rules right, c: only VLM
    right). Small p = the two engines really differ on this field, not just by chance."""
    from math import comb
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["gen", "score"])
    p.add_argument("--model", choices=["xiaomi", "paddle"], required=True)
    p.add_argument("--task", choices=["kie", "kie2", "kie3", "kie4", "text", "spotting", "ocr"], required=True)
    p.add_argument("--sets", nargs="+", choices=list(SETS), required=True)
    p.add_argument("--vram-gb", type=float, default=3.0, help="cap for the PyTorch allocator (GPU is shared)")
    p.add_argument("--max-mp", type=float, default=1.00352, help="downscale photos to this many megapixels")
    p.add_argument("--dump", action="store_true", help="score: save per-receipt predictions (dev sets only)")
    p.add_argument("--rules-ref", help="score: compare with the rules at this commit (required for sealed sets)")
    p.add_argument("--combine", action="store_true", help="score: also score engines.hybrid.combine on sealed sets")
    p.add_argument("--qr", action="store_true", help="score: take the fiscal fields from the QR code (engines.fiscal_qr)")
    p.add_argument("--tiebreak", choices=["paddle"], help="score: a third reading breaks total ties in combine")
    args = p.parse_args()
    gen(args) if args.mode == "gen" else score(args)


if __name__ == "__main__":
    main()
