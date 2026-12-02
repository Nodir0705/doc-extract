"""Classic PP-OCR engine via RapidOCR (ONNX Runtime).

Pipeline inside RapidOCR:  detector (finds text boxes) -> crop each box ->
angle classifier (flips upside-down crops) -> recognizer (CTC, reads the crop).

The detector is script-agnostic, so we always use PP-OCRv6. The recognizer is NOT:
each one can only output characters in its dictionary (see Part 8). So `rec` picks it.
Project scope is Uzbek Latin + Russian + English, and "cyrillic" covers all three (default):
    "v6"       PP-OCRv6 small  : Chinese + Latin           (no Cyrillic)
    "cyrillic" PP-OCRv5 mobile : Cyrillic incl. ў қ ғ ҳ + Latin

Defaults are the measured best settings on 72 real Uzbek photos (details in the README):
    angle_cls=True   total read 71% -> 99% (sideways photos: 7% -> 100%)        KEEP
    fix_script=True  shop name 81% -> 86%, no cost                              KEEP
    det="small"      1.2 s/photo. "medium" reads dates better (90% -> 97%) but costs 2.9 s/photo,
                     so it is offered as the accurate mode, not the default.
Rejected after measuring:
    coreml=True      3.3x SLOWER: photos and crops have dynamic shapes, CoreML recompiles/falls back
    rec batch 16/32  slower: crops in a batch are padded to the widest one
    max_side 1280    -11 pts on receipt numbers: the whole photo shrinks, so crops lose pixels
"""

import time
from pathlib import Path

import cv2
import numpy as np
from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

from engines.base import OCRLine, OCRResult
from engines.layout import group_rows
from engines.orient import looks_upside_down, row_balance, upright
from engines.postprocess import fix_mixed_script

REC_CONFIGS = {
    "v6": {"Rec.ocr_version": OCRVersion.PPOCRV6, "Rec.model_type": ModelType.SMALL},
    "cyrillic": {"Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE,
                 "Rec.lang_type": LangRec.CYRILLIC},
}
DET_SIZES = {"tiny": ModelType.TINY, "small": ModelType.SMALL, "medium": ModelType.MEDIUM}


class PPOCREngine:
    def __init__(self, rec: str = "cyrillic", det: str = "small", angle_cls: bool = True,
                 fix_script: bool = True, coreml: bool = False, auto_orient: bool = False,
                 overrides: dict | None = None):
        if rec not in REC_CONFIGS:
            raise ValueError(f"rec must be one of {list(REC_CONFIGS)}")
        if det not in DET_SIZES:
            raise ValueError(f"det must be one of {list(DET_SIZES)}")
        self.rec, self.fix_script, self.auto_orient, self.angle_cls = rec, fix_script, auto_orient, angle_cls
        self.name = f"ppocrv6-{det}-det+{rec}-rec" + ("+cls" if angle_cls else "") + \
                    ("+fix" if fix_script else "") + ("+coreml" if coreml else "") + ("+orient" if auto_orient else "")
        params = {
            "Global.log_level": "warning",
            "Global.use_cls": angle_cls,
            "Det.ocr_version": OCRVersion.PPOCRV6,
            "Det.model_type": DET_SIZES[det],
            # CoreML = Apple's on-device ML framework; lets ONNX Runtime use the M-series GPU/Neural Engine.
            "EngineConfig.onnxruntime.use_coreml": coreml,
            **REC_CONFIGS[rec],
            **(overrides or {}),          # raw RapidOCR settings, for experiments
        }
        self._ocr = RapidOCR(params=params)

    def read_text(self, image: np.ndarray | str | Path) -> OCRResult:
        if isinstance(image, (str, Path)):
            image = cv2.imread(str(image))
        t0 = time.perf_counter()
        rotation = 0
        if self.auto_orient:
            image, rotation = upright(image, self._ocr)
        lines = self._read(image)
        if self.auto_orient and looks_upside_down(group_rows(lines)):
            # The page-level vote turned an upright page upside down (or missed one): read it
            # again at 180 degrees and keep that pass only if its rows now look upright and the
            # recognizer is not less sure of them.
            again = self._read(cv2.rotate(image, cv2.ROTATE_180))
            u2, r2 = row_balance(group_rows(again))
            if r2 > u2 and _mean_score(again) >= _mean_score(lines) - 0.01:
                lines, rotation = again, (rotation + 180) % 360
        latency = (time.perf_counter() - t0) * 1000
        return OCRResult(lines=lines, latency_ms=latency, rotation=rotation)

    def _read(self, image: np.ndarray) -> list[OCRLine]:
        # Pass every switch explicitly: RapidOCR's call options are STICKY (a call with
        # use_rec=False changes the engine's settings for all later calls).
        out = self._ocr(image, use_det=True, use_cls=self.angle_cls, use_rec=True)
        lines = []
        if out.boxes is not None:
            for box, text, score in zip(out.boxes, out.txts, out.scores):
                if self.fix_script:
                    text = fix_mixed_script(text)
                lines.append(OCRLine(text=text, poly=np.asarray(box).tolist(), score=float(score), model=self.rec))
        return lines


def _mean_score(lines: list[OCRLine]) -> float:
    return float(np.mean([l.score for l in lines])) if lines else 0.0


if __name__ == "__main__":
    import sys

    engine = PPOCREngine(rec=sys.argv[2] if len(sys.argv) > 2 else "cyrillic")
    res = engine.read_text(sys.argv[1])
    print(f"{engine.name}: {len(res.lines)} lines in {res.latency_ms:.0f} ms")
    for line in res.lines:
        print(f"  {line.score:.2f}  {line.text}")
