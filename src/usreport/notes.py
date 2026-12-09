"""Read a handwritten sonographer worksheet (phase 1-2 of doc/handwritten-notes-plan.md).

Pipeline: normalise the photo -> OCR the PRINTED labels -> anchor every value region to its label -> read each
region -> validate with the same formulas as the GE capture (validate.verify).

Phase status: anchoring and region placement are the real work here. The reader is a stand-in: RapidOCR
recognition on a tight, underline-stripped crop. A spike on one real sheet showed no stock offline reader gets
handwriting right reliably (about half the digit strings), so EVERY handwritten value is a suggestion: it is
flagged for review unless a formula confirms it. Checkmarks, circled options and words are not read yet.

Privacy: unmatched OCR text is dropped (identifier areas are never kept) and nothing here logs values.
"""
import difflib
import math
import re
import statistics

import cv2
import numpy as np
from PIL import Image, ImageOps

from . import crosscheck, formremoval, notes_schema as ns
from .schema import SLOTS, SLOT_BY_KEY
try:
    from .validate import verify
except ImportError:  # older validate.py without the formula tick marks: flags only, nothing is ever "verified"
    from .validate import validate as _validate

    def verify(values, repeats=None):
        return _validate(values, repeats), {}

FUZZY = 0.82
MIN_ANATOMY_ANCHORS = 4  # fewer found: this is not the worksheet (or the photo is unusable)


class NotesError(ValueError):
    """The page could not be read as the worksheet; the message is safe to show the reviewer."""


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


# ---------------------------------------------------------------- normalise
def prepare(img):
    """Upright (EXIF), RGB array in the photo's own polarity, and whether it is light ink on a dark ground."""
    rgb = np.asarray(ImageOps.exif_transpose(img).convert("RGB"))
    return rgb, float(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).mean()) < 110


def ocr_lines(arr):
    """Line-level RapidOCR on an RGB array -> [{text, x0, y0, x1, y1, angle}]."""
    ver, eng = crosscheck._load()
    bgr = arr[:, :, ::-1]
    if ver == "v1":
        res, _ = eng(bgr)
        items = [(b, t, s) for b, t, s in (res or [])]
    else:
        out = eng(bgr)
        items = [] if out.boxes is None else list(zip(out.boxes, out.txts, out.scores))
    lines = []
    for b, t, s in items:
        p = np.asarray(b, dtype=float)
        lines.append(dict(text=t, x0=p[:, 0].min(), x1=p[:, 0].max(), y0=p[:, 1].min(), y1=p[:, 1].max(), score=float(s),
                          angle=math.degrees(math.atan2(p[1, 1] - p[0, 1], p[1, 0] - p[0, 0]))))
    return lines


def skew_angle(lines):
    """Median tilt of the wide printed lines, in degrees (positive = clockwise as drawn)."""
    a = [l["angle"] for l in lines if (l["x1"] - l["x0"]) > 3 * (l["y1"] - l["y0"])]
    return statistics.median(a) if len(a) >= 5 else 0.0


def rotate(arr, deg):
    h, w = arr.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), deg, 1.0)
    return cv2.warpAffine(arr, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


# ---------------------------------------------------------------- anchoring
def _score(anchor, line):
    want, got = _norm(anchor.text), _norm(line["text"])
    if anchor.exact or len(want) <= 4:
        s = 1.0 if got.startswith(want) else 0.0
    else:
        r = difflib.SequenceMatcher(None, want, got[:len(want)]).ratio()
        s = r if r >= FUZZY else 0.0
    if anchor.need and anchor.need not in line["text"].lower():
        s *= 0.5  # a lookalike without the tell-tale text only wins when nothing better exists (OCR may split the line)
    return s


def locate(lines, width, right_x=None, tol=0.0):
    """{anchor key: line} for every printed label found. One line serves one anchor; missing labels are absent."""
    found, used = {}, set()
    cands = []
    for a in ns.anchors():
        for i, l in enumerate(lines):
            cx = (l["x0"] + l["x1"]) / 2
            if (a.col == "left" and cx > width * 0.5) or (a.col == "right" and cx < width * 0.5):
                continue
            if right_x is not None and a.col == "right" and abs(l["x0"] - right_x) > tol:
                continue  # right-column labels line up with the measurement box; drops lookalikes mid-line ("Previous growth: EFW")
            s = _score(a, l)
            if s:
                cands.append((s, len(_norm(a.text)), -l["y0"], a, i))
    for s, _, _, a, i in sorted(cands, key=lambda c: (-c[0], -c[1], c[2])):
        if a.key not in found and i not in used:
            found[a.key] = lines[i]
            used.add(i)
    return found


def unit_px(found):
    """u: printed row pitch of the anatomy list, from the labels actually found (pairs of any distance)."""
    order = [f"anat:{n}" for n, _, _ in ns.ANATOMY]
    pts = [(i, (found[k]["y0"] + found[k]["y1"]) / 2) for i, k in enumerate(order) if k in found]
    pitches = [(y2 - y1) / (i2 - i1) for (i1, y1), (i2, y2) in zip(pts, pts[1:])]
    pitches += [(y2 - y1) / (i2 - i1) for (i1, y1), (i2, y2) in zip(pts, pts[2:])]
    return (statistics.median(pitches), len(pts)) if len(pts) >= MIN_ANATOMY_ANCHORS and pitches else (None, len(pts))


def roi_box(roi, line, u, shape):
    """(x, y, w, h) in pixels, clamped to the image."""
    x = line["x0"] + roi.dx * u
    if roi.edge:
        x = line["x0"] + (len(_label_of(roi.anchor)) * ns.CHAR_U + roi.dx) * u
    cy, h, w = (line["y0"] + line["y1"]) / 2, roi.dh * u, roi.dw * u
    H, W = shape[:2]
    x0, y0 = max(0, int(x)), max(0, int(cy - h / 2))
    x1, y1 = min(W, int(x + w)), min(H, int(cy + h / 2))
    return x0, y0, max(0, x1 - x0), max(0, y1 - y0)


def _label_of(anchor_key):
    for a in ns.anchors():
        if a.key == anchor_key:
            return a.text
    return ""


# ---------------------------------------------------------------- reading a region
def crop_ink(gray, light_on_dark):
    """Tight crop prepared for recognition: dark ink on white, underline and full-height streaks removed, 3x."""
    c = 255 - gray if light_on_dark else gray
    c = cv2.createCLAHE(2.0, (4, 4)).apply(c)
    _, bw = cv2.threshold(c, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    ink = 255 - bw
    h, w = ink.shape
    if w > 12:
        under = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(12, int(w * 0.6)), 1)))
        ink = cv2.subtract(ink, under)
    if h > 12:
        streak = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(8, int(h * 0.92)))))
        ink = cv2.subtract(ink, streak)
    out = cv2.copyMakeBorder(255 - ink, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
    return cv2.resize(out, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)


def ink_crop(ink):
    """Recognition input from an already-cleaned (soft) ink crop (255 = strong ink): dark on white, padded, 3x."""
    out = cv2.copyMakeBorder(255 - ink, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
    return cv2.resize(out, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)


def _rec(img):
    """Recognition only (no detection) on a prepared crop -> (text, score)."""
    ver, eng = crosscheck._load()
    bgr = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    try:
        if ver == "v1":
            res, _ = eng(bgr, use_det=False, use_cls=False, use_rec=True)
            return (res[0][0], float(res[0][1])) if res else ("", 0.0)
        out = eng(bgr, use_det=False, use_cls=False)
        return (out.txts[0], float(out.scores[0])) if out.txts else ("", 0.0)
    except Exception:
        return "", 0.0


_CONFUSED = str.maketrans({"l": "1", "I": "1", "|": "1", "O": "0", "o": "0"})


def parse_number(text, unit):
    """(value or None, note or None). Whole-number units drop any point; mm without a point gets one inferred
    before the last digit, and says so."""
    t = text.translate(_CONFUSED)
    digits = re.sub(r"[^0-9.]", "", t)
    if not re.search(r"\d", digits):
        return None, None
    if unit in ("weeks", "days", "grams", "percent", "bpm"):
        d = digits.replace(".", "")
        return int(d), None
    digits = digits.strip(".")
    if digits.count(".") > 1:
        return None, "unreadable"
    if "." not in digits and unit == "mm" and len(digits) >= 3:
        return float(digits[:-1] + "." + digits[-1]), "decimal point inferred"
    return float(digits), None


# ---------------------------------------------------------------- the whole sheet
def analyse(img):
    """Upright, deskewed page with its printed labels located: {arr, dark, gray, found, u, n_anat, skew}.
    Raises NotesError when the printed worksheet is not recognisable."""
    arr, dark = prepare(img)
    lines = ocr_lines(arr)
    ang = skew_angle(lines)
    if abs(ang) > 0.4:
        arr = rotate(arr, ang)
        lines = ocr_lines(arr)
    H, W = arr.shape[:2]
    found = locate(lines, W)
    u, n_anat = unit_px(found)
    xs = [found[k]["x0"] for k, _ in ns.ROWS if k in found]
    if u and len(xs) >= 3:  # second pass with the right column's left edge known
        found = locate(lines, W, statistics.median(xs), 3 * u)
    if u is None:
        raise NotesError(f"This does not look like the worksheet: only {n_anat} of {len(ns.ANATOMY)} printed anatomy labels "
                         f"were found (need {MIN_ANATOMY_ANCHORS}). Use a straight, well-lit photo of the whole sheet.")
    return dict(arr=arr, dark=dark, gray=cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY), found=found, u=u, n_anat=n_anat, skew=ang)


def clean_ink(page, form="auto"):
    """(ink with the printed layer removed or None, how). form: auto = blank template if there is one, else estimated;
    estimate = never use the template; off = no removal (the old per-crop cleanup is used instead)."""
    if form == "off":
        return None, "off"
    gray, dark, u, found = page["gray"], page["dark"], page["u"], page["found"]
    ink, soft = formremoval.ink_mask(gray, dark, u, soft=True)
    try:
        tmpl = formremoval.load_template(analyse_template) if form == "auto" else None
    except (NotesError, OSError):  # unreadable or unrecognisable blank: use the estimate rather than fail the page
        tmpl = None
    if tmpl is not None:
        reg = formremoval.register(tmpl["gray"], tmpl["dark"], tmpl["found"], found, gray.shape, tmpl["u"])
        if reg is not None:
            warped, _ = reg
            return formremoval.keep_soft(soft, formremoval.remove(ink, formremoval.refine(warped, ink, u), u, tol=max(1, round(u * formremoval.TOL_U)))), "template"
    return formremoval.keep_soft(soft, formremoval.remove(ink, formremoval.estimated_mask(ink, u, found), u)), "estimated"


def analyse_template(img):
    return analyse(img)


def read_sheet(img, form="auto"):
    """Result in the same shape as extract.extract, plus `rois`, `other`, `anatomy`, and the upright display
    image under `display` (dark ink on white; the server stores it, not the original). `form_removal` says whether a
    blank template, an estimate, or nothing was used to separate the printed layer from the handwriting."""
    page = analyse(img)
    arr, dark, gray, found, u, n_anat, ang = (page[k] for k in ("arr", "dark", "gray", "found", "u", "n_anat", "skew"))
    H, W = arr.shape[:2]
    clean, how = clean_ink(page, form)
    values = {s.key: None for s in SLOTS}
    out_rois, other, anatomy, notes, low = [], {}, {}, {}, set()
    for roi in ns.rois():
        line = found.get(roi.anchor)
        r = dict(key=roi.key, group=roi.group, kind=roi.kind, label=roi.label, found=line is not None, text="", box=None)
        if line is not None:
            x, y, w, h = roi_box(roi, line, u, arr.shape)
            if w > 4 and h > 4:
                r["box"] = [x / W, y / H, w / W, h / H]
                if roi.kind == "number" and roi.group in ("epic", "other"):  # anatomy mm cells wait for the phase 3 reader: no formula backs them
                    txt, score = _rec(crop_ink(gray[y:y + h, x:x + w], dark) if clean is None else ink_crop(clean[y:y + h, x:x + w]))
                    val, note = parse_number(txt, roi.unit)
                    r.update(text=txt, score=round(score, 2))
                    if roi.group == "epic":
                        values[roi.key] = val
                        if note:
                            notes[roi.key] = note
                        if score < 0.6 and val is not None:
                            low.add(SLOT_BY_KEY[roi.key].letter)
                    elif val is not None:
                        other[roi.key] = val
        out_rois.append(r)
    issues, verified = verify(values)
    for s in SLOTS:  # handwriting is a suggestion: flag unless a formula confirmed it or already flagged it
        if s.key not in notes and (s.letter in verified or s.letter in issues):
            continue
        roi = next(r for r in out_rois if r["key"] == s.key)
        if not roi["found"]:
            msg = "printed label not found on this photo: enter by hand"
        elif values[s.key] is None:
            msg = "no number read from the handwriting: enter by hand"
        else:
            msg = (notes[s.key] + "; " if s.key in notes else "") + "handwriting suggestion" + ("" if s.letter in verified else ", not confirmed by a formula") + ": check the crop"
        issues.setdefault(s.letter, []).append({"level": "warn", "msg": msg})
    issues = {k: v for k, v in issues.items() if v}
    disp = Image.fromarray(255 - gray if dark else gray)
    return dict(values=values, repeats={}, issues=issues, verified=verified, low_conf=sorted(low), conf={}, psm=None, lines=[],
                crosscheck=dict(status="off", primary="rapidocr-handwriting-v0", disagree=[]), rois=out_rois, other=other,
                anatomy=anatomy, display=disp, form_removal=how, skew=round(ang, 2), unit_px=round(u, 1),
                labels_found=sum(k.startswith("anat:") for k in found), labels_total=len(ns.ANATOMY))
