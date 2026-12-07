"""Does separating the printed form from the handwriting help? Reads one worksheet photo with each form-removal mode
and compares against a local reference file. Prints COUNTS ONLY (no values). Usage:
    python tools/bench_notes_form.py data/notes_truth/sample1.json [--template path/to/blank.png]
The reference is whatever a person read off the sheet; with one sheet this is a smoke test, not an accuracy figure."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
args = sys.argv[1:]
if "--template" in args:
    i = args.index("--template"); os.environ["NOTES_TEMPLATE"] = args[i + 1]; del args[i:i + 2]
from PIL import Image  # noqa: E402
from usreport import notes  # noqa: E402
from usreport.schema import SLOT_BY_KEY  # noqa: E402

truth = json.load(open(args[0], encoding="utf-8"))
img = Image.open(ROOT / truth["image"])
modes = [("off (old per-crop cleanup)", "off"), ("estimated form mask", "estimate")]
if "NOTES_TEMPLATE" in os.environ:
    modes.append(("blank template", "auto"))
print(f"{len(truth['values'])} reference fields")
for name, mode in modes:
    r = notes.read_sheet(img, form=mode)
    ok = wrong_flag = silent = unread = 0
    for k, want in truth["values"].items():
        got, letter = r["values"][k], SLOT_BY_KEY[k].letter
        if got is not None and abs(got - want) < 1e-6:
            ok += 1
        elif got is None:
            unread += 1
        elif letter in r["issues"] or letter in r["low_conf"]:
            wrong_flag += 1
        else:
            silent += 1
    print(f"{name:28s} used={r['form_removal']:9s} correct {ok:2d}  wrong&flagged {wrong_flag:2d}  unread {unread:2d}  wrong&SILENT {silent}")
