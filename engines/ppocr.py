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
        # Once the PAGE is upright, a per-crop 180-degree flip can only be wrong: on upright pages
        # the classifier flipped short or symmetric crops ("8000" read as "0008").
        use_cls = self.angle_cls and not self.auto_orient
        lines = self._read(image, use_cls)
        if self.auto_orient and (rotation >= 180 or looks_upside_down(group_rows(lines))):
            # The page vote flipped the page (it is wrong on some upright pages), or the rows look
            # mirrored: read the other orientation too and keep the one the recognizer reads
            # with more confidence (upside-down text gets clearly lower scores).
            again = self._read(cv2.rotate(image, cv2.ROTATE_180), use_cls)
            if _better(again, lines):
                lines, rotation = again, (rotation + 180) % 360
        latency = (time.perf_counter() - t0) * 1000
        return OCRResult(lines=lines, latency_ms=latency, rotation=rotation)

    def _read(self, image: np.ndarray, use_cls: bool) -> list[OCRLine]:
        # Pass every switch explicitly: RapidOCR's call options are STICKY (a call with
        # use_rec=False changes the engine's settings for all later calls).
        out = self._ocr(image, use_det=True, use_cls=use_cls, use_rec=True)
        lines = []
        if out.boxes is not None:
            for box, text, score in zip(out.boxes, out.txts, out.scores):
                if self.fix_script:
                    text = fix_mixed_script(text)
                lines.append(OCRLine(text=text, poly=np.asarray(box).tolist(), score=float(score), model=self.rec))
        return lines


def _mean_score(lines: list[OCRLine]) -> float:
    return float(np.mean([l.score for l in lines])) if lines else 0.0


def _better(a: list[OCRLine], b: list[OCRLine]) -> bool:
    """Is reading a more likely upright than reading b? Clearly higher recognizer confidence wins;
    when the scores are close, the reading whose rows end in amounts (R - U) wins."""
    sa, sb = _mean_score(a), _mean_score(b)
    if abs(sa - sb) > 0.02:
        return sa > sb
    ua, ra = row_balance(group_rows(a))
    ub, rb = row_balance(group_rows(b))
    return ra - ua > rb - ub


if __name__ == "__main__":
    import sys

    engine = PPOCREngine(rec=sys.argv[2] if len(sys.argv) > 2 else "cyrillic")
    res = engine.read_text(sys.argv[1])
    print(f"{engine.name}: {len(res.lines)} lines in {res.latency_ms:.0f} ms")
    for line in res.lines:
        print(f"  {line.score:.2f}  {line.text}")
