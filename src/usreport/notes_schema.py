"""Handwritten sonographer worksheet: what is printed (anchors) and where the handwriting sits relative to it.

Printed labels are found by OCR; every value region (ROI) is then placed relative to its label, never at fixed
pixel positions. Distances are in `u`, the printed row pitch of the anatomy list (about 22 px on a 1200 px wide
photo), so they survive a different photo size. Offsets were measured on ONE real sheet and are provisional
until calibrated on more sheets (doc/handwritten-notes-plan.md, phase 5).

Groups: `epic` = the 23 Epic slots (same keys as schema.py, typed through the usual plan); `other` = items on the
sheet that have no Epic slot in v1 (shown, never typed); `anatomy` = the structure checklist (Seen column).
"""
from dataclasses import dataclass

CHAR_U = 0.38  # width of one printed label character in u, to estimate where a label ends


@dataclass(frozen=True)
class Anchor:
    key: str
    text: str            # printed label as OCR should see it
    col: str = "any"     # left | right | any half of the page
    need: str = ""       # substring the OCR line must also contain (tells a box row from a lookalike elsewhere)
    exact: bool = False  # short labels: normalised prefix must match exactly


@dataclass(frozen=True)
class Roi:
    key: str             # schema key (epic), or "other:<name>" / "seen:<structure>"
    anchor: str
    kind: str            # number | word | check | text
    group: str           # epic | other | anatomy
    dx: float            # left edge, in u, from the label's left edge (edge=False) or estimated right edge (edge=True)
    dw: float            # width in u
    edge: bool = False
    unit: str = ""       # mm | weeks | days | grams | percent | bpm | cm | ""
    label: str = ""      # shown to the reviewer for non-epic fields
    dh: float = 1.6      # height in u, centred on the label line (box rows are packed tighter than the others)


@dataclass(frozen=True)
class Printed:
    """A printed token sitting beside a value (units, '=', 'w', 'd', '%'), placed relative to its row label like a Roi.
    Used to mask the printed layer when there is no blank form. Measured on one sheet; provisional."""
    anchor: str
    dx: float
    dw: float
    dh: float = 1.1


ROWS = (("bpd", "BPD"), ("hc", "HC"), ("ac", "AC"), ("fl", "FL"), ("hl", "HL"), ("tcd", "Cere"))

ANCHORS = (
    [Anchor(k, t, "right", need="mm", exact=True) for k, t in ROWS]
    + [Anchor("aua", "AUA", "right", exact=True), Anchor("efw", "EFW", "right", exact=True),
       Anchor("fhr", "Fetal Heart Rate", "right"), Anchor("cervix", "Cervical Length", "right"),
       Anchor("mvp", "MVP", "right", exact=True), Anchor("placenta", "Placenta location", "right"),
       Anchor("position", "Fetal Position", "right")]
)

# Anatomy checklist, in sheet order (left column). (name, printed label, has an mm value in the Seen cell)
ANATOMY = (
    ("lat_vent", "Lat Vent <10mm", True), ("choroid", "Choroid Plexus", False), ("falx", "Midline Falx", False),
    ("csp", "CSP", False), ("cerebellum", "Cerebellum/Vermis", False), ("cist_magna", "Cist Magna <10mm", True),
    ("neck", "Neck/Thyroid Trv", False), ("nuchal", "Nuchal Fold", True), ("nose", "Nose/Lips", False),
    ("profile", "Profile", False), ("nasal_bone", "Nasal Bone", True), ("palate", "Palate", False),
    ("mandible", "Mandible", False), ("orbits", "Orbits/Lens", False), ("heart4", "4 Chamber Heart", False),
    ("rvot", "RVOT", False), ("lvot", "LVOT", False), ("ivs", "IVS", False), ("situs", "Situs", False),
    ("aortic_arch", "Aortic Arch", False), ("bicaval", "Bicaval", False), ("ductal_arch", "Ductal Arch", False),
    ("3vv", "3VV", False), ("3trach", "3 Trach View", False), ("diaphragm", "Diaphragm", False),
    ("cord_insert", "Umbilical Cord Insert", False), ("stomach", "Stomach", False), ("r_kidney", "Right Kidney", False),
    ("l_kidney", "Left Kidney", False), ("r_renal_art", "Right Renal Artery", False),
    ("l_renal_art", "Left Renal Artery", False), ("gallbladder", "Gallbladder", False), ("bladder", "Bladder", False),
    ("3vc", "3VC", False), ("c_spine", "C Spine", False), ("t_spine", "T Spine", False), ("l_spine", "L Spine", False),
    ("s_spine", "S Spine", False), ("r_arm", "Right Arm", False), ("r_hand", "Right Hand/Fingers", False),
    ("l_arm", "Left Arm", False), ("l_hand", "Left Hand/Fingers", False), ("r_leg", "Right Leg", False),
    ("r_foot", "Right Foot", False), ("l_leg", "Left Leg", False), ("l_foot", "Left Foot", False),
    ("genitals", "Genitals", False),
)
ANAT_SEEN_DX, ANAT_SEEN_DW = 8.3, 3.0  # Seen column, from the label's left edge

_BOX = {"mm": (2.2, 3.2), "w": (8.0, 2.2), "d": (11.5, 2.3), "pct": (14.3, 2.4)}  # measurement box columns


def _epic():
    r = []
    for k, _ in ROWS:
        r += [Roi(f"{k}_mm", k, "number", "epic", *_BOX["mm"], unit="mm", dh=1.3),
              Roi(f"{k}_w", k, "number", "epic", *_BOX["w"], unit="weeks", dh=1.3),
              Roi(f"{k}_d", k, "number", "epic", *_BOX["d"], unit="days", dh=1.3)]
    r += [Roi("ac_pct", "ac", "number", "epic", *_BOX["pct"], unit="percent", dh=1.3),
          Roi("us_w", "aua", "number", "epic", 4.2, 2.2, unit="weeks"),
          Roi("us_d", "aua", "number", "epic", 7.7, 1.8, unit="days"),
          Roi("efw_g", "efw", "number", "epic", 2.0, 2.8, unit="grams"),
          Roi("efw_pct", "efw", "number", "epic", 7.3, 2.2, unit="percent")]
    return r


OTHER = (
    Roi("other:fhr", "fhr", "number", "other", 0.3, 3.2, edge=True, unit="bpm", label="Fetal heart rate (bpm)"),
    Roi("other:cervix", "cervix", "number", "other", 0.3, 4.0, edge=True, unit="cm", label="Cervical length (cm)"),
    Roi("other:mvp", "mvp", "number", "other", 0.3, 3.0, edge=True, unit="cm", label="MVP (cm)"),
    Roi("other:placenta", "placenta", "word", "other", 0.3, 6.0, edge=True, label="Placenta location"),
    Roi("other:position", "position", "word", "other", 0.3, 6.0, edge=True, label="Fetal position"),
)


def rois():
    """Every region the sheet can yield, in display order."""
    out = _epic() + list(OTHER)
    for name, text, has_mm in ANATOMY:
        out.append(Roi(f"seen:{name}", f"anat:{name}", "number" if has_mm else "check", "anatomy",
                       ANAT_SEEN_DX, ANAT_SEEN_DW, unit="mm" if has_mm else "", label=text, dh=1.1))
    return out


def anchors():
    return list(ANCHORS) + [Anchor(f"anat:{n}", t, "left") for n, t, _ in ANATOMY]


def _printed():
    out = []
    for k, _ in ROWS:
        out += [Printed(k, 5.4, 2.5), Printed(k, 10.2, 0.9), Printed(k, 13.9, 0.7), Printed(k, 16.7, 1.1)]  # mm=, w, d, %
    out += [Printed("aua", 6.5, 0.7), Printed("aua", 10.9, 0.7), Printed("efw", 4.5, 2.1), Printed("efw", 10.0, 0.8)]  # w, d, gms, %
    return out


PRINTED = tuple(_printed())
