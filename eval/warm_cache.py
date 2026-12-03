"""Fill the OCR cache in parallel, so the scoreboard afterwards only re-scores.

    python -m eval.warm_cache                       # every DEV image the scoreboard reads
    python -m eval.warm_cache --workers 4 --threads 2
    python -m eval.warm_cache --sets sroie-test cord uzbek-fresh cdek   # sealed test images (OCR only, nothing is scored)

Every engine change (ppocr.py, orient.py, postprocess.py, base.py) invalidates the cache, and the
scoreboard reads ~540 images one by one. Here N processes each run their own engine with a small
ONNX Runtime thread pool. The thread count is NOT part of the cache key: it does not change what
the engine reads (at most float rounding, the same noise as running on another CPU).
"""

import argparse
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from eval.run_field_eval import samples

_engine = None


def _init(threads: int) -> None:
    global _engine
    from engines.ppocr import PPOCREngine
    _engine = PPOCREngine(auto_orient=True, overrides={
        "EngineConfig.onnxruntime.intra_op_num_threads": threads,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
    })


def _read(image: str) -> float:
    from engines.cache import cached_read
    t0 = time.perf_counter()
    cached_read(_engine, Path(image))
    return time.perf_counter() - t0


def images(sets: list[str]) -> list[str]:
    out = []
    for s in sets:
        if s == "sroie-test":
            out += [str(i) for i, _, g, _ in samples("sroie") if g == "test"]
        elif s in ("cord", "uzbek-fresh", "cdek"):
            out += [str(i) for i, _, _, _ in samples(s)]
        else:                                           # dev sets, exactly as eval.scoreboard reads them
            out += [str(i) for i, _, g, _ in samples(s) if not (g == "test" and s != "uzbek")]
    return list(dict.fromkeys(out))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--sets", nargs="+", default=["uzbek", "sroie", "cord-val", "synth"])
    p.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 4))
    p.add_argument("--threads", type=int, default=2, help="ONNX Runtime threads per worker")
    args = p.parse_args()
    todo = images(args.sets)
    print(f"{len(todo)} images, {args.workers} workers x {args.threads} threads", flush=True)
    _init(args.threads)          # download/verify the model files ONCE, before workers race on them
    t0 = time.perf_counter()
    with ProcessPoolExecutor(args.workers, initializer=_init, initargs=(args.threads,)) as ex:
        for n, _ in enumerate(ex.map(_read, todo, chunksize=4), 1):
            if n % 50 == 0 or n == len(todo):
                print(f"  {n}/{len(todo)}  {time.perf_counter() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    main()
