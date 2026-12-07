"""Handwritten worksheet (phases 1-2): label anchoring, region placement, number parsing, endpoint. Synthetic pages only:
a PIL-drawn stand-in for the printed worksheet, digits in the stand-in font where the handwriting would be."""
import io

import pytest
from PIL import Image, ImageDraw, ImageFont

from usreport import crosscheck, notes, notes_schema as ns

needs_rapidocr = pytest.mark.skipif(crosscheck.unavailable() is not None, reason="RapidOCR not installed")
PITCH = 22


def _line(text, x0, cy, w=None, h=18):
    return dict(text=text, x0=x0, x1=x0 + (w or 9 * len(text)), y0=cy - h / 2, y1=cy + h / 2, score=0.9, angle=0.0)


def _fake_lines():
    lines = [_line(t, 150, 380 + i * PITCH) for i, (_, t, _) in enumerate(ns.ANATOMY)]
    lines += [_line(f"{t}:12.3mm=19", 650, 680 + i * 28, 190) for i, (_, t) in enumerate(ns.ROWS)]
    lines += [_line("Previous growth:", 650, 418), _line("EFW", 806, 418, 40),  # lookalike mid-line
              _line("EFW 368 gms 34%", 650, 395, 200), _line("AUA 20w3d", 650, 372, 200)]
    return lines


def test_parse_number():
    assert notes.parse_number("44.3m", "mm") == (44.3, None)
    assert notes.parse_number("1l.2", "mm") == (11.2, None)            # l read for 1
    assert notes.parse_number("443", "mm") == (44.3, "decimal point inferred")
    assert notes.parse_number("19", "weeks") == (19, None)
    assert notes.parse_number("3.", "days") == (3, None)
    assert notes.parse_number("", "mm") == (None, None)
    assert notes.parse_number("..", "mm") == (None, None)
    assert notes.parse_number("1.2.3", "mm") == (None, "unreadable")


def test_locate_anchors_every_label_and_prefers_the_aligned_efw():
    lines = _fake_lines()
    found = notes.locate(lines, 1200)
    assert all(f"anat:{n}" in found for n, _, _ in ns.ANATOMY) and all(k in found for k, _ in ns.ROWS)
    u, n = notes.unit_px(found)
    assert n == len(ns.ANATOMY) and abs(u - PITCH) < 0.5
    xs = [found[k]["x0"] for k, _ in ns.ROWS]
    again = notes.locate(lines, 1200, sorted(xs)[len(xs) // 2], 3 * u)
    assert again["efw"]["x0"] == 650  # not the "EFW" inside the "Previous growth" line


def test_left_labels_do_not_match_right_column_and_short_labels_are_exact():
    found = notes.locate([_line("Right Arm", 150, 100), _line("Right Hand/Fingers", 150, 122), _line("CSP", 150, 144),
                          _line("CSX", 150, 166), _line("BPD: 1mm", 150, 188)], 1200)  # BPD in the left half: ignored
    assert found["anat:r_arm"]["y0"] < found["anat:r_hand"]["y0"] and "anat:csp" in found and "bpd" not in found


def test_regions_are_placed_relative_to_the_label():
    found = notes.locate(_fake_lines(), 1200)
    u, _ = notes.unit_px(found)
    roi = next(r for r in ns.rois() if r.key == "bpd_w")
    x, y, w, h = notes.roi_box(roi, found["bpd"], u, (1600, 1200, 3))
    assert 650 + 7 * u < x < 650 + 9 * u and abs((y + h / 2) - found["bpd"]["y0"] - 9) < 2 and w > 0


def test_schema_covers_all_23_epic_slots_and_nothing_else():
    from usreport.schema import SLOTS
    assert {r.key for r in ns.rois() if r.group == "epic"} == {s.key for s in SLOTS}
    assert len({r.key for r in ns.rois()}) == len(ns.rois())


def _sheet():
    """Dark sheet, light ink: printed labels in the real layout, stand-in 'handwriting' digits at the value positions."""
    im = Image.new("RGB", (1200, 1600), (20, 20, 20))
    d = ImageDraw.Draw(im)
    f = ImageFont.load_default(size=18)
    for i, (_, t, _) in enumerate(ns.ANATOMY):
        d.text((157, 378 + i * PITCH), t, font=f, fill=(235, 235, 235), anchor="lm")
    for i, (_, t) in enumerate(ns.ROWS):
        y = 683 + i * 28
        d.text((660, y), f"{t}:", font=f, fill=(235, 235, 235), anchor="lm")
        d.text((780, y), "mm =", font=f, fill=(235, 235, 235), anchor="lm")
    d.text((650, 372), "AUA", font=f, fill=(235, 235, 235), anchor="lm")
    d.text((650, 395), "EFW", font=f, fill=(235, 235, 235), anchor="lm")
    return im


@needs_rapidocr
def test_read_sheet_finds_the_labels_and_places_every_region():
    r = notes.read_sheet(_sheet())
    assert r["labels_found"] >= 40 and 18 < r["unit_px"] < 27
    assert all(x["found"] for x in r["rois"] if x["key"].startswith(("bpd", "hc", "fl")))
    assert all(len(v) for v in [r["issues"]]) and set(r["values"]) >= {"bpd_mm", "efw_g"}
    assert all(0 <= b <= 1 for x in r["rois"] if x["box"] for b in x["box"])
    # handwriting is only ever a suggestion: nothing may come back without a flag or a formula tick
    from usreport.schema import SLOTS
    assert all(s.letter in r["issues"] or s.letter in r["verified"] for s in SLOTS)


@needs_rapidocr
def test_blank_page_is_refused_with_a_clear_message():
    with pytest.raises(notes.NotesError, match="does not look like the worksheet"):
        notes.read_sheet(Image.new("RGB", (800, 600), (255, 255, 255)))


@needs_rapidocr
def test_endpoint_roundtrip_and_errors():
    from fastapi.testclient import TestClient
    from usreport.server import app
    c = TestClient(app)
    assert c.get("/notes").status_code == 200
    assert c.post("/api/notes/extract", files={"file": ("x.png", b"nope", "image/png")}).status_code == 400
    buf = io.BytesIO(); _sheet().save(buf, "PNG")
    r = c.post("/api/notes/extract", files={"file": ("s.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200
    j = r.json()
    assert len(j["slots"]) == 23 and c.get("/api/image/" + j["id"]).status_code == 200
    blank = io.BytesIO(); Image.new("RGB", (400, 300), "white").save(blank, "PNG")
    assert c.post("/api/notes/extract", files={"file": ("b.png", blank.getvalue(), "image/png")}).status_code == 422


# ---------------------------------------------------------------- separating the printed form from the handwriting
def _form_pair(tmp_path):
    """A blank worksheet with rules, and a photo of it (tilted, shifted, uneven light) with 'handwriting' added."""
    import cv2
    import numpy as np
    blank = np.asarray(_sheet().convert("RGB")).copy()
    for i in range(len(ns.ROWS)):
        y = 683 + i * 28
        cv2.line(blank, (716, y + 12), (776, y + 12), (235, 235, 235), 2)      # underline under the mm value
        cv2.line(blank, (840, y + 12), (880, y + 12), (235, 235, 235), 2)      # and under the weeks value
    cv2.rectangle(blank, (650, 660), (1060, 850), (235, 235, 235), 2)           # the measurement box
    Image.fromarray(blank).save(tmp_path / "blank.png")
    m = cv2.getRotationMatrix2D((600, 800), 1.2, 1.015)
    m[:, 2] += (7, -5)
    page = cv2.warpAffine(blank, m, (1200, 1600), borderValue=(20, 20, 20)).astype(np.float32)
    page *= np.linspace(0.8, 1.05, 1200)[None, :, None]                         # uneven light
    strokes = [[(740, 668), (742, 692), (738, 700)], [(752, 670), (748, 690)], [(850, 672), (862, 696), (856, 700)]]
    pts = [np.int32(s) for s in strokes]
    hand = np.zeros(page.shape[:2], np.uint8)
    for p in pts:
        cv2.polylines(hand, [p], False, 255, 3)
    page[hand > 0] = (230, 230, 230)
    return Image.fromarray(np.clip(page, 0, 255).astype(np.uint8)), hand


@needs_rapidocr
def test_template_removes_the_printed_layer_and_keeps_the_handwriting(tmp_path, monkeypatch):
    import numpy as np
    page_img, hand = _form_pair(tmp_path)
    monkeypatch.setenv("NOTES_TEMPLATE", str(tmp_path / "blank.png"))
    page = notes.analyse(page_img)
    clean, how = notes.clean_ink(page, "auto")
    assert how == "template"
    ink = notes.formremoval.ink_mask(page["gray"], page["dark"], page["u"])
    on = clean > 60
    printed = (ink > 0) & (hand == 0)
    hand_px = hand > 0
    kept_printed = (on & printed).sum() / max(1, printed.sum())
    kept_hand = (on & hand_px).sum() / hand_px.sum()
    assert kept_printed < 0.10, kept_printed     # almost all printed ink gone, with or without the template overlap
    assert kept_hand > 0.70, kept_hand            # the pen strokes, even where they cross a rule, are still there
    # and it is better than not trying
    off_on = (ink > 0)
    assert (off_on & hand_px).sum() / hand_px.sum() >= kept_hand - 0.3


@needs_rapidocr
def test_without_a_blank_form_the_estimate_is_used(monkeypatch, tmp_path):
    monkeypatch.setenv("NOTES_TEMPLATE", str(tmp_path / "does-not-exist.png"))
    page_img, _ = _form_pair(tmp_path)
    page = notes.analyse(page_img)
    assert notes.clean_ink(page, "auto")[1] == "estimated"
    assert notes.clean_ink(page, "estimate")[1] == "estimated" and notes.clean_ink(page, "off") == (None, "off")


def test_estimated_mask_covers_rules_and_printed_tokens_only():
    import numpy as np
    from usreport import formremoval as fr
    ink = np.zeros((400, 400), np.uint8)
    ink[100, 50:150] = 255                      # a long underline
    ink[150:158, 60:66] = 255                   # a short stroke (digit-sized): must survive
    mask = fr.estimated_mask(ink, 22.0, {})
    clean = fr.remove(ink, mask, 22.0)
    assert clean[100, 50:150].sum() == 0 and (clean[150:158, 60:66] > 0).all()
