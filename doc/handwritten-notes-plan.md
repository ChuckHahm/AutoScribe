# Plan: handwritten sonographer notes (new "Notes" tab)

Status: PLAN, nothing built yet. Written 2026-11-22. Supersedes the line in `PLAN.md` ("Handwritten sheet is out of scope").
Sample: `images/ManualNotesNov21_2026.JPEG` (gitignored; treat as PHI-adjacent even though the header is blacked out). This plan names fields only, never values.

## 1. What the sample shows

A printed "Detailed Anatomy / Growth / Follow-up / Doppler / Cervix" worksheet. **Typewritten text = field labels; handwriting = values.** Photographed from a screen/paper: light ink on a dark background, glare, vertical streaks, slight tilt, redaction boxes over the identifiers.

Handwriting comes in five kinds, and each needs a different reader:

| Kind | Where on the sheet | Reader needed |
|---|---|---|
| **Numbers** | BPD/HC/AC/FL/HL/Cere box (mm, weeks, days, %); EGA, AUA, EFW, FHR, cervical length, MVP, Lat Vent / Cist Magna / Nuchal Fold / Nasal Bone mm | Digit recogniser (0-9, "."), constrained by field range |
| **Checkmarks** | ~50 anatomy rows, "Seen" column (and empty "Prev. Seen") | Ink-present / not-present per row, not OCR |
| **Circled choice** | "Anatomy" in the title, Rt/Lt Ov Y/N, TVS/TA, fetal sex | Which option has an ellipse around it |
| **Short words** | Placenta location, fetal position, placental grade | Small-vocabulary word match (Ant/Post/Fundal, Vertex/Breech/..., grade) |
| **Free text / codes** | Initials, genetic testing, obstetric history (G/P code), indication | Best-effort transcription, always shown as "check me", never typed |

Key finding: **all 23 Epic slots (A-W) appear on this sheet** (6 measurement rows x mm/weeks/days, AUA weeks/days, EFW g, EFW %, AC %). The notes page can therefore feed the same Epic plan as the GE capture. About 25 more items on the sheet have no Epic slot in v1 (FHR, cervical length, placenta, MVP, position, ovaries, the anatomy checklist).

## 2. Hard rules this feature must keep (from CLAUDE.md)

- **Local only.** No cloud vision/handwriting API (tempting for accuracy, forbidden by the PHI rule). Models must run offline and ship in the wheel or a one-time local download that setup.py performs.
- **Reviewer approves every value.** Handwriting is less reliable than screen text, so the default is more flags, not fewer. Wrong-and-silent stays the metric.
- **Identifier zone is never read.** Name, MR#, date, DOB/EDD area are excluded from OCR by design (not just redacted in the sample); logs hold slot letters, counts and timings only.
- Images live in memory only (same LRU as `server.py`). No new disk writes except the opt-in failure capture.
- Typing uses the existing `/api/transcribe` path, so dry-run and abort behaviour carry over.

## 3. The new tab and page

- Route `/notes`, template `templates/notes.html`, script `static/notes.js`. Add a **Notes** link to the header `<nav>` in `user.html` and `dev.html` (nav is currently Report | Developer). Reuse `app.css`, `call()`, `post()`, `$`.
- **Card 1, Choose image** (replaces "Capture"): file picker, drag-and-drop, paste from clipboard. No screen capture. Dev-only button "Load sample sheet" for synthetic pages.
- The image is shown with **overlay boxes** on every recognised region, coloured by status. Clicking a table row highlights its box; clicking a box focuses its row.
- **Card 2, Review**, three groups in one table:
  1. *Epic fields A-W*: same columns as the Report page (letter, label, value, check) **plus a handwriting crop thumbnail** next to each value, so the reviewer compares ink to number without hunting on the photo.
  2. *Other findings (not typed in v1)*: FHR, cervical length, placenta, MVP, position, ovaries, sex. Editable, shown, not sent to Epic.
  3. *Anatomy checklist*: one row per structure, Seen / Not seen / Unclear.
- Same **Transcribe to Epic** button, countdown, Stop button and status line; it posts group 1 only.
- Banner on the page: "Handwriting is read less reliably than screen text. Check every value against the crop."

## 4. Backend design

New files (existing modules are not restructured):

| File | Role |
|---|---|
| `notes_schema.py` | Field catalogue for the sheet: key, printed label text, kind (number/check/circle/word/text), range, unit, Epic slot letter or `None`, relative ROI offset from its label |
| `notes.py` | Pipeline: normalise -> locate labels -> crop ROIs -> recognise -> validate. Returns the same shape as `extract()` (`values`, `issues`, `low_conf`, `verified`, `crosscheck`) plus `rois` (boxes) so `renderGrid` logic can be shared |
| `notes_synth.py` | Synthetic handwritten sheets for tests and benchmarks |
| `server.py` | `POST /api/notes/extract` (upload), `GET /api/notes/crop/{id}/{key}` (memory-only crop); `/api/approve` and `/api/transcribe` reused unchanged |
| `tools/bench_notes.py` | Accuracy and silent-error counts by field kind, logged to `qa/accuracy-trend.md` |

### Pipeline

1. **Normalise.** Orientation, deskew/perspective from the sheet border, invert to dark-on-light, suppress the long vertical streaks (morphological line removal), CLAHE for glare. Output a canonical-size page.
2. **Anchor on the printed labels.** RapidOCR reads typewritten text well (this is the part it is good at). Find labels ("BPD:", "Cervical Length:", "Fetal Heart Rate:", "Lat Vent", ...) with fuzzy match, then derive each value ROI from the label box (right of it, or in the Seen column on the same row). **No fixed pixel coordinates**, same philosophy as label-anchored `extract.py`; the sheet template can shift between photos. If a label is not found, its fields are blank and flagged, never guessed.
3. **Recognise per ROI**, using the reader for its kind:
   - Numbers: strip the printed underline, crop tight, run the digit reader with a charset limited to `0-9 .`. Output top-2 candidates with scores.
   - Checkmarks: ink area ratio in the Seen cell vs. an empty Prev. Seen cell on the same sheet as the baseline. Ambiguous ratio -> "Unclear".
   - Circles: detect an ellipse/closed loop overlapping each option's label box.
   - Words: recognise, then snap to vocabulary by edit distance; no snap -> flag with raw text.
4. **Cross-check** (mirrors `crosscheck.py`): two independent recognisers on numeric crops; **any disagreement flags the field**, values unchanged. Candidate pair decided in the Phase 0 spike (see section 6).
5. **Validate** by reusing `validate.py` and `hadlock.py`. This is the strongest tool we have: the sheet records mm **and** weeks **and** days for each measurement, so the age-vs-size formula, EFW-vs-Hadlock, and AUA-vs-mean-of-ages checks (see `doc/derived-values.md`) catch a misread digit even when both engines agree. A formula match earns the green tick; a mismatch turns the whole row red. Add: handwriting-specific confusion checks (1/7, 4/9, 5/6, 0/6, dropped decimal point, as the existing `_pct` decimal-loss fix does).
6. **Policy:** a handwritten number with no formula ✓ and no two-engine agreement is **amber by default**. Only fields that survive both tests show clean.

### Cross-source check (later, high value)
If the reviewer has both a GE capture and a notes page for the same patient, compare the 23 slots and flag every difference. Independent sources agreeing is far stronger evidence than either alone. Needs a small "session" holding both results in memory.

## 5. Testing and measurement

- **Synthetic sheets**: render the printed template with several open-licence handwriting fonts (jitter, slant, stroke width, pen colour), then apply `synth.py`'s photo degradation plus the dark-background, streak and glare effects seen in the sample. Ground truth known, so silent errors are countable (n and severity recorded, as elsewhere).
- **Real data is the bottleneck.** There is exactly one real sheet. Hand-label it into gitignored `data/notes_truth/` and treat it as a smoke test only, not an accuracy number. The Nov 21 decision already gates this on Brian sending de-identified sheets; **ask for 20+ across several sonographers' handwriting** before claiming any accuracy.
- pytest: `tests/test_notes.py` (anchoring, each reader on synthetic crops, validator wiring, endpoint with an in-memory image, no-PHI-in-logs assertion). Run with `.venv/bin/python -m pytest -q`.
- Acceptance gate for "usable": silent errors ~0 on synthetic AND on every real labelled sheet; accuracy reported per field kind (numbers / checks / circles / words) because they will differ a lot.

## 6. Phases and exit gates

| Phase | Work | Exit gate |
|---|---|---|
| 0. Spike (about 2 days) | Run on the one real sheet: do RapidOCR (rec only on crops), Tesseract digits mode, and one offline handwriting model (e.g. TrOCR-handwritten via ONNX, or a small digit CNN trained on MNIST-style data plus synthetic) read the measurement box? Check install size and Python 3.13 compatibility (RapidOCR 1.4.4 known problem) | Pick the recogniser pair, or decide numbers need keyed entry with ROI crops as an aid |
| 1. Page shell | `/notes` route, nav links, upload, overlay, review table with crops, all values empty/manual; works end to end into Epic dry run | Reviewer could type values by hand using the page |
| 2. Anchoring | Normalise + label location + ROI generation | All ROIs land on the right cell on the sample and on synthetic with tilt/glare |
| 3. Readers | Numbers, checkmarks, circles, words | Per-kind accuracy measured on synthetic |
| 4. Validation and flags | Reuse formulas, confusion pairs, amber-by-default policy | Silent errors ~0 on synthetic (n >= 100) |
| 5. Real-sheet calibration | Brian's sheets; tune ROI offsets and thresholds | Silent 0 on all real labelled sheets |
| 6. Epic mapping | Slots A-W to `epic.build_plan`; decide extras | Dry-run typing through `/epicsim` is correct |
| 7. Cross-source | GE capture vs notes comparison | Disagreements flagged in the UI |

TRACKER/QA upkeep when a phase ships: `TRACKER.md` row, `qa/accuracy-trend.md` rows (build, dataset, severity, n), `bizdev/decision-log.md` entry for the engine choice.

## 7. Risks

- **Handwriting accuracy is the real unknown.** Off-the-shelf offline OCR is poor on cursive and cramped digits. Mitigation: constrained charsets, the formula cross-checks, amber default, crop thumbnails. Fallback is a crop-assisted keying page, which is still faster than looking back and forth.
- **One sample, one sonographer's hand.** Do not generalise until more sheets arrive.
- **Template drift.** Other clinics/sonographers use other worksheets; the label-anchored design is meant to survive layout shifts but not a different form.
- **Model weight and install friction** (torch is large; ONNX preferred). Must work from `setup.py` on the reviewer's Mac without internet at run time.
- **Scope vs. business decision.** The Nov 21 call said report completion is not committed and viability comes first; this feature is that viability test, so keep Phases 0-4 cheap and gate Phases 5+ on the result.

## 8. Questions for Chuck / Brian

1. Runtime input for notes: phone photo of the paper, a flatbed scan, or a photo of a screen (the sample looks like a photo of a lit screen or inverted scan)?
2. Should the extra fields (FHR, cervical length, placenta, etc.) go into Epic in v1? If so, Epic needs slots for them (today only A-W exist).
3. Is the sheet layout the same for all sonographers at the reviewer's clinic?
4. Which is wanted first: notes page alone, or the notes-vs-GE cross-check?
5. May I add a handwriting-font dependency (OFL fonts) and one ONNX model to the install?

## 9. Phase 0 spike results (2026-11-22, one real sheet, scratch venv, nothing added to the project)

Scored on the six measurement-box mm values only (reference = my own visual reading of the sheet, unverified; counts only, no values recorded here).

| Reader | Result | Notes |
|---|---|---|
| RapidOCR, full page (det+rec) | Printed labels: **19 of 20** anchors found. Handwriting mostly garbled | Anchoring plan is viable. Do not read handwriting from the full-page pass; a bug in the spike matched the left-column "Cerebellum" for "Cere", so the anchor matcher must be region-aware (right-hand box only) and prefer the longest match |
| RapidOCR, rec-only on tight crops | about 2 of 6 mm strings right | Underline removal helped; leading digit and decimal point often lost |
| Tesseract digits (psm 7) | about 1 of 6 | Not useful on handwriting; keep for printed text only |
| TrOCR-small-handwritten | about 1-2 of 6 | Not recommended |
| TrOCR-base-handwritten | about 3 of 6 digit strings, 2 of 3 correct weeks/days where legible | Best of the stock readers, but drops decimal points and leading "1"s; needs torch (about 1.3 GB model plus torch), awkward for the reviewer's Mac and for the Python 3.13 limit |

Conclusions:
1. **No stock offline reader reads this handwriting reliably.** Roughly half the digit strings come out right, and the errors are the dangerous kind (dropped decimal, dropped leading digit).
2. The errors are largely **repairable by the formula checks**: an mm value with a lost decimal or leading 1 fails the age-vs-size and EFW checks, and the plausible-range snap (the same idea as the existing `_pct` decimal fix) can propose the fix. This confirms the section 4 design, and makes validation the core of the feature rather than an add-on.
3. Recommendation (decision needed): **do Phase 1 and 2 now** (page, upload, crops beside each value, label anchoring), ship the page as a crop-assisted entry form where recognised values are only *suggestions*, then build a purpose-trained digit reader (connected-component segmentation + small digit CNN trained on real digits such as EMNIST plus Brian's sheets, ONNX, no torch) in Phase 3 and measure it against TrOCR-base. Skip TrOCR for the shipped build unless the digit CNN fails.
4. One sheet cannot rank readers. The real sheets from Brian remain the gate for any accuracy claim.
5. Process note: the spike's scratch crops and `spike*.json` hold handwriting from a real sheet; they live in the session scratchpad only and should be deleted when this work is done.

## 10. Status: phases 1-2 built (2026-11-22)

Shipped on branch `failure-harness-and-bakeoff` (uncommitted): `/notes` tab (nav link on all three pages), `notes_schema.py`, `notes.py`, `POST /api/notes/extract`, `static/notes.js`, `templates/notes.html`, `tests/test_notes.py` (8 tests; full suite 54 pass).

| Gate | Result on the one real sheet |
|---|---|
| Phase 1: reviewer can use the page end to end | Yes: upload/drop/paste, overlay boxes, crop beside every value, Epic table, other findings, anatomy checklist, Transcribe button reusing `/api/transcribe` (notes rows tagged `src: notes` in metrics so they do not mix with screen-capture stats) |
| Phase 2: all regions land on the right cell | 47/47 printed labels anchored, 75/75 regions placed, checked by overlay on the sample and by a synthetic sheet in tests. Needed two fixes found by the overlay: right-column labels must line up with the measurement box (else "EFW" inside "Previous growth" wins), and lookalike matches without the tell-tale text are down-weighted rather than banned |
| Reader (stand-in) | 17 of 23 Epic slots get a number, all 23 flagged; the formula checks already mark several as wrong (implausible weeks, Hadlock mismatch). **Not an accuracy claim**: one sheet |

Known gaps, in order of the plan: anatomy checkmarks, circled options and words are not read (phase 3); anatomy mm cells are left empty on purpose; region offsets come from one sheet (phase 5); tilt correction is implemented but untested on a tilted photo; a 90-degree-rotated photo is not handled. Next: phase 3 (digit reader) and the synthetic handwriting benchmark (needs the font/dependency answer, plan section 8 Q5).

## 11. Form removal (2026-11-22): separate the printed form from the handwriting

Idea (Chuck): register and subtract the blank form so only the handwriting is left. Built as `formremoval.py`, working on a thresholded ink mask (not raw pixels), with two sources for the "printed layer" mask:

- **Blank template** (`data/notes_template/blank.png|jpg`, or `$NOTES_TEMPLATE`): analysed once (same OCR + anchors as a page), registered to each photo by homography on the shared printed labels, refined by ECC, grown by a small tolerance and subtracted; strokes cut by a removed rule are healed. **Built and unit-tested on a synthetic blank + tilted/shifted photo (printed ink left 0%, pen strokes kept 77%); not yet run against a real blank.** Drop the file in the folder; the page says which mode it used.
- **Estimated (no blank)**: long thin rules (underlines, box borders, photo streaks) plus the printed tokens (`mm =`, `w`, `d`, `%`, `gms`) at their offsets from each row label (`notes_schema.PRINTED`, measured on one sheet).

Measured on the one real sheet with `tools/bench_notes_form.py` against my own (unverified) reading of 22 fields; counts only:

| Mode | correct | wrong, flagged | unread | wrong and silent |
|---|---|---|---|---|
| off (old per-crop cleanup) | 6 | 11 | 5 | 0 |
| estimated form mask | 8 | 9 | 5 | 0 |

Honest reading: a small gain (+2 correct, -2 wrong) on one sheet, within noise for n=22 and one writer. Visually the printed layer is clearly gone (the trailing "1" from the "mm" mark, underlines, streaks). Lessons: hard-binarised, thinned strokes made the stock reader worse (fixed by passing soft anti-aliased ink); removing long horizontal runs also eats the horizontal strokes of digits that sit on an underline (2, 5, L), which only a registered template with a small tolerance can avoid; do not tune further on one sheet. The remaining errors are the reader's, which is Phase 3.

To do when a blank arrives: put it in `data/notes_template/`, run `python tools/bench_notes_form.py data/notes_truth/sample1.json --template <blank>` and compare the third row. Ask Brian for the blank and several filled sheets (the per-pixel median of registered sheets also gives a template).
