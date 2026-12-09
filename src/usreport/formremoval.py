"""Separate handwriting from the printed worksheet before it is read.

Most early misreads on the handwritten sheet were printed ink inside the crop (underline, box border, the "mm =",
"w", "d", "%" marks next to a value) being read as digits. This module builds a mask of the printed layer and removes it
from the page's ink before any region is cropped.

Two ways to get the mask, the better one is used when available:

  template   A blank worksheet (data/notes_template/blank.* or $NOTES_TEMPLATE). It is registered to the photo using
             the printed labels both images share (homography), refined by ECC alignment, and its ink is subtracted.
  estimated  No blank form: long straight lines (underlines, box borders, column rules, photo streaks) plus the known
             positions of the printed tokens, relative to each row label. Approximate, but needs nothing.

Work is done on a thresholded INK mask, never raw pixels, because glare, streaks and background differ per photo.
Handwriting that crosses a removed line leaves a gap; a small closing restricted to the removed pixels heals it.
Nothing is written to disk and nothing is logged.
"""
import os
from pathlib import Path

import cv2
import numpy as np

from . import notes_schema as ns

MIN_MATCHES = 8     # anchors shared with the template needed to trust a homography
TOL_U = 0.14        # a registered template's ink is grown by this much (in u) to absorb registration error


def ink_mask(gray, dark, u, soft=False):
    """255 where there is ink (the writing and printing), robust to uneven light: threshold of the local contrast.
    soft=True also returns the contrast itself scaled to 0-255 (anti-aliased strokes read better than hard binary)."""
    bright = gray if dark else 255 - gray
    bg = cv2.GaussianBlur(bright, (0, 0), max(3.0, 3 * u))
    diff = cv2.subtract(bright, bg)
    diff = cv2.GaussianBlur(diff, (0, 0), 0.8)
    t, _ = cv2.threshold(np.clip(diff, 0, 255).astype(np.uint8), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mask = ((diff > max(12.0, t * 0.8)) * 255).astype(np.uint8)
    if not soft:
        return mask
    top = max(1.0, float(np.percentile(diff[mask > 0], 90))) if mask.any() else 255.0
    return mask, np.clip(diff.astype(np.float32) / top * 255, 0, 255).astype(np.uint8)


def keep_soft(soft, clean):
    """The soft ink image restricted to what survived removal (grown a little so stroke edges keep their shading)."""
    return cv2.bitwise_and(soft, cv2.dilate(clean, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))))


def _runs(ink, ksize):
    return cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, ksize))


def estimated_mask(ink, u, found):
    """The printed layer with no template: long rules, plus printed tokens at their known offsets from each row label."""
    h, w = ink.shape
    k = max(3, int(round(u * 0.12)))
    lines = cv2.bitwise_or(_runs(ink, (max(15, int(1.8 * u)), 1)), _runs(ink, (1, max(15, int(3.2 * u)))))
    mask = cv2.dilate(lines, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    for tok in ns.PRINTED:
        line = found.get(tok.anchor)
        if line is None:
            continue
        cy = (line["y0"] + line["y1"]) / 2
        x0 = int(max(0, line["x0"] + tok.dx * u)); x1 = int(min(w, line["x0"] + (tok.dx + tok.dw) * u))
        y0 = int(max(0, cy - tok.dh * u / 2)); y1 = int(min(h, cy + tok.dh * u / 2))
        if x1 > x0 and y1 > y0:
            mask[y0:y1, x0:x1] = 255
    return mask


def register(t_gray, t_dark, t_found, p_found, p_shape, t_u):
    """Warp the template's ink onto the photo. Returns the warped ink mask, or None if the two cannot be aligned."""
    keys = [k for k in t_found if k in p_found]
    if len(keys) < MIN_MATCHES:
        return None
    src = np.float32([[t_found[k]["x0"], (t_found[k]["y0"] + t_found[k]["y1"]) / 2] for k in keys])
    dst = np.float32([[p_found[k]["x0"], (p_found[k]["y0"] + p_found[k]["y1"]) / 2] for k in keys])
    H, inl = cv2.findHomography(src, dst, cv2.RANSAC, max(4.0, t_u * 0.4))
    if H is None or inl is None or int(inl.sum()) < MIN_MATCHES:
        return None
    ph, pw = p_shape
    t_ink = ink_mask(t_gray, t_dark, t_u)
    warped = cv2.warpPerspective(t_ink, H, (pw, ph), flags=cv2.INTER_NEAREST)
    return warped, H


def refine(warped, page_ink, u):
    """ECC alignment of the warped template ink to the page ink (small residual shifts). Falls back to the input."""
    try:
        a = cv2.GaussianBlur(page_ink, (0, 0), 2).astype(np.float32) / 255
        b = cv2.GaussianBlur(warped, (0, 0), 2).astype(np.float32) / 255
        m = np.eye(3, dtype=np.float32)
        crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-5)
        _, m = cv2.findTransformECC(a, b, m, cv2.MOTION_HOMOGRAPHY, crit, None, 5)
        out = cv2.warpPerspective(warped, m, (warped.shape[1], warped.shape[0]), flags=cv2.INTER_NEAREST + cv2.WARP_INVERSE_MAP)
        # accept only if it explains more of the page's ink than the unrefined warp did
        return out if _overlap(out, page_ink, u) >= _overlap(warped, page_ink, u) else warped
    except cv2.error:
        return warped


def _overlap(mask, ink, u):
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    m = cv2.dilate(mask, k)
    return float((m & ink).sum()) / max(1.0, float(mask.sum()))


def remove(ink, mask, u, tol=0):
    """Ink with the printed layer taken out, then strokes that crossed a removed rule joined back up. `tol` (px) grows
    the mask to absorb registration error: 0 for the estimated mask (it is built from the page's own ink), larger for
    a registered template."""
    grown = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_RECT, (2 * tol + 1,) * 2)) if tol else mask
    kept = cv2.bitwise_and(ink, cv2.bitwise_not(grown))
    gap = max(5, int(round(u * 0.3)) | 1)  # a pen stroke across a removed rule is cut by about the rule's thickness
    close = cv2.morphologyEx(kept, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (1, gap)))
    return cv2.bitwise_or(kept, cv2.bitwise_and(close, grown))


# ---------------------------------------------------------------- the blank form, when there is one
_template = {"path": None, "mtime": None, "data": None}


def template_path():
    env = os.environ.get("NOTES_TEMPLATE")
    if env:
        return Path(env)
    folder = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parents[2] / "data")) / "notes_template"
    for ext in ("png", "jpg", "jpeg", "JPG", "JPEG", "tif", "tiff"):
        p = folder / f"blank.{ext}"
        if p.exists():
            return p
    return None


def load_template(analyse):
    """(gray, dark, found, u) of the blank form, analysed once and cached; None if there is no usable blank.
    `analyse(rgb)` is notes.analyse (OCR + anchors), passed in to avoid an import cycle."""
    p = template_path()
    if p is None or not p.exists():
        return None
    st = (str(p), p.stat().st_mtime)
    if _template["path"] == st[0] and _template["mtime"] == st[1]:
        return _template["data"]
    from PIL import Image
    data = analyse(Image.open(p))
    _template.update(path=st[0], mtime=st[1], data=data)
    return data
