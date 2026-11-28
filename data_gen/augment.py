"""Step C: make a clean render look like a phone photo of a real receipt.

Why: a model trained only on perfect images fails on real photos. This gap is
called the "domain gap" (synthetic vs real). Augmentation narrows it.

Every GEOMETRIC change (perspective, rotation, resize) must also be applied to
the word boxes, otherwise the boxes no longer match the text.
PIXEL changes (blur, noise, JPEG, lighting) do not move text, so boxes stay.
"""

import random

import cv2
import numpy as np
from PIL import Image


def _box_to_poly(box: list[int]) -> list[list[float]]:
    x0, y0, x1, y1 = box
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]   # clockwise from top-left


def _transform(polys: np.ndarray, M: np.ndarray) -> np.ndarray:
    """Apply a 3x3 perspective matrix to an (N, 4, 2) array of points."""
    if len(polys) == 0:
        return polys
    pts = polys.reshape(-1, 1, 2).astype(np.float32)
    return cv2.perspectiveTransform(pts, M).reshape(-1, 4, 2)


def augment(img: Image.Image, words: list[dict], rng: random.Random):
    """Return (RGB uint8 array, words with 'poly' = 4 corner points)."""
    nprng = np.random.default_rng(rng.randint(0, 2**32 - 1))
    receipt = np.array(img, dtype=np.float32)
    h, w = receipt.shape
    polys = np.array([_box_to_poly(wd["box"]) for wd in words], dtype=np.float32).reshape(-1, 4, 2)

    # 1. Faded thermal print: lighter ink.
    fade = rng.uniform(0.55, 1.0)
    receipt = 255 - (255 - receipt) * fade

    # 2. Paper tint (slightly yellow/grey), grayscale -> RGB.
    tint = np.array([rng.uniform(0.92, 1.0), rng.uniform(0.92, 1.0), rng.uniform(0.85, 1.0)])
    receipt_rgb = receipt[..., None] * tint[None, None, :]

    # 3. Put the receipt on a background (table) with room around it.
    pad = int(0.12 * max(h, w))
    H, W = h + 2 * pad, w + 2 * pad
    bg_color = np.array([rng.randint(40, 200) for _ in range(3)], dtype=np.float32)
    background = bg_color + nprng.normal(0, 8, (H, W, 3))

    # 4. Perspective: move each corner randomly + small rotation = phone held at an angle.
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    if rng.random() < 0.25:                      # 25% look like flat scans (no perspective)
        dst = src + pad
    else:
        jitter = 0.05 * max(h, w)
        dst = src + pad + nprng.uniform(-jitter, jitter, (4, 2)).astype(np.float32)
        angle = np.deg2rad(rng.uniform(-5, 5))
        center = dst.mean(axis=0)
        rot = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]], dtype=np.float32)
        dst = (dst - center) @ rot.T + center
    M = cv2.getPerspectiveTransform(src, dst.astype(np.float32))

    warped = cv2.warpPerspective(receipt_rgb, M, (W, H), flags=cv2.INTER_LINEAR)
    mask = cv2.warpPerspective(np.ones((h, w), np.float32), M, (W, H))[..., None]
    out = warped * mask + background * (1 - mask)      # receipt where mask=1, table elsewhere
    polys = _transform(polys, M)                       # SAME matrix for the boxes

    # 5. Uneven lighting / shadow: multiply by a smooth gradient.
    gx, gy = np.meshgrid(np.linspace(0, 1, W), np.linspace(0, 1, H))
    direction = rng.uniform(0, 2 * np.pi)
    grad = np.cos(direction) * gx + np.sin(direction) * gy
    grad = (grad - grad.min()) / (np.ptp(grad) + 1e-6)
    out *= (1 - rng.uniform(0, 0.4) * grad)[..., None]

    # 6. Sensor noise + blur (out of focus or hand shake).
    out += nprng.normal(0, rng.uniform(0, 8), out.shape)
    out = np.clip(out, 0, 255).astype(np.uint8)
    r = rng.random()
    if r < 0.3:
        k = rng.choice([3, 5])
        out = cv2.GaussianBlur(out, (k, k), 0)
    elif r < 0.45:                                     # motion blur: average along a line
        k = rng.choice([5, 7])
        kernel = np.zeros((k, k), np.float32)
        kernel[k // 2, :] = 1 / k
        out = cv2.filter2D(out, -1, kernel)

    # 7. Downscale big images, then JPEG compression artifacts.
    scale = min(1.0, 1600 / max(H, W))
    if scale < 1.0:
        out = cv2.resize(out, (int(W * scale), int(H * scale)), interpolation=cv2.INTER_AREA)
        polys = polys * scale
    # 8. Whole-photo rotation by 90/180/270 degrees. Real photos are often taken sideways or
    #    upside down (34 of 163 real Uzbek photos are "sideways"); without this, synthetic data
    #    never exposes the orientation problem. np.rot90 turns 90 deg counter-clockwise, which maps
    #    a point (x, y) to (y, W - x), where W is the width BEFORE the turn.
    if rng.random() < 0.3:
        for _ in range(rng.choice([1, 2, 3])):
            w_before = out.shape[1]
            out = np.rot90(out)
            polys = np.stack([polys[..., 1], w_before - polys[..., 0]], axis=-1)

    ok, buf = cv2.imencode(".jpg", np.ascontiguousarray(out[..., ::-1]), [cv2.IMWRITE_JPEG_QUALITY, rng.randint(40, 95)])
    out = cv2.imdecode(buf, cv2.IMREAD_COLOR)[..., ::-1]   # OpenCV uses BGR, we keep RGB

    new_words = [{"text": wd["text"], "poly": np.round(p, 1).tolist()} for wd, p in zip(words, polys)]
    return np.ascontiguousarray(out), new_words
