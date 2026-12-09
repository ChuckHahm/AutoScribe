"""Cross-checks on an extracted record. The reviewer still approves everything;
these tell her where to look first and what has been confirmed.

Three kinds of result, all per Epic slot:
  VERIFIED  a value that the page's own numbers reproduce through a published formula (shown as a check mark)
  ERROR     a formula mismatch big enough that a value is certainly wrong somewhere (red)
  WARN      a smaller mismatch, or a statistical outlier worth a second look (amber)

Which slots are derived from which, and how far each formula can be trusted, is in DERIVED below and in
doc/derived-values.md. Tolerances come from the one real report we have (formula residuals measured against GE's
own numbers); anything not measured is marked GUESS and needs clinical review.
"""
import math
import statistics

from . import hadlock
from .schema import MEASUREMENTS, SLOT_BY_KEY, SLOTS

# Broad physiologic bounds (mm) for a mid-trimester anatomy scan, ~14-32 weeks.
MM_RANGE = {
    "bpd": (25, 90), "hc": (90, 320), "ac": (80, 330),
    "fl": (12, 70), "hl": (12, 65), "tcd": (12, 40),
}
GA_TOL_DAYS = {"hl": 10, "tcd": 10}  # approximate formulas (Jeanty, Hill): only a gross mismatch is flagged

# --- Which values are derived from formulas ---------------------------------------------------------------------------
# status: "verified"  formula reproduced GE's numbers on the real report (residuals in the comment) -> can earn a check mark
#         "approximate" formula is only an approximation (HL residual was +5.7 d on the real report) -> never a check mark
#         "not derivable" GE computes it from something that is not among the 23 fields
FORMULA_ROWS = ("bpd", "hc", "ac", "fl")  # Hadlock; real-report residuals -0.30, -0.08, -0.41, -0.26 days
DERIVED = [
    dict(outputs=[f"{m}_{x}" for x in "wd"], inputs=[f"{m}_mm"], formula=f"Hadlock {m.upper()} age", status="verified")
    for m in FORMULA_ROWS
] + [
    dict(outputs=["hl_w", "hl_d"], inputs=["hl_mm"], formula="Jeanty HL age (approximated here)", status="approximate"),
    dict(outputs=["tcd_w", "tcd_d"], inputs=["tcd_mm"], formula="Hill transcerebellar age (approximated here)", status="approximate"),
    dict(outputs=["us_w", "us_d"], inputs=[f"{m}_mm" for m in FORMULA_ROWS],
         formula="ultrasound age (AUA) = mean of the BPD/HC/AC/FL ages; GE may average only the rows ticked in its AUA column",
         status="verified"),
    dict(outputs=["efw_g"], inputs=["ac_mm", "bpd_mm", "fl_mm", "hc_mm"],
         formula="Hadlock 4-parameter EFW", status="verified"),  # real-report residual +0.04 g (0.01%)
    dict(outputs=["efw_pct", "ac_pct"], inputs=[], formula="GE growth percentile (GP): needs the clinical dating, which is not on "
         "the page (real report: EFW 308 g is at the Hadlock median for its age, but GE prints 13.7%)", status="not derivable"),
]

# --- Tolerances -----------------------------------------------------------------------------------------------------
MATCH_DAYS = 1.0       # a GA within this of the formula is a match (real-report residuals were all <= 0.41 d)
ERROR_DAYS = 3.0       # beyond this a GA is red; between the two it is amber
US_MATCH_DAYS = 1.5    # ultrasound age vs mean of the four formula ages (rounding of four values + GE row selection)
EFW_MATCH_G, EFW_MATCH_FRAC = 1.5, 0.005   # EFW matches within 1.5 g or 0.5% (real-report residual 0.01%)
EFW_ERROR_FRAC = 0.04  # beyond 4% red; between match and 4% amber (a digit slip such as 448 vs 445 is only 0.7%)
# Statistical sanity checks. All are amber and none is derived from our one real report: GUESS, needs clinical review.
OUTLIER_DAYS = 21     # GUESS: a biometry age this far from the median of the others. On 2000 correct synthetic records (scatter SD 5 d,
#                        itself a guess) 14 d flagged 7.6%, 18 d 1.7%, 21 d 0.95%, 28 d 0.1%: tune on real data and with clinical input
EFW_SIGMA = 0.15       # GUESS: SD of ln(EFW) around the Hadlock-1991 median for age
EFW_Z_LIMIT = 3.0
PCT_TAIL = 3.0         # a percentile under 3 or over 97
REPEAT_SPREAD = 0.05   # GUESS: a repeat measurement more than 5% from the others


def _safe(fn, *args):
    """Cross-checks run on possibly garbage OCR numbers; never let them raise."""
    try:
        return fn(*args)
    except (OverflowError, ValueError, ZeroDivisionError):
        return None


def _plausible(m, mm):
    lo, hi = MM_RANGE[m]
    return mm is not None and lo <= mm <= hi


def _issue(issues, key, level, msg):
    issues.setdefault(SLOT_BY_KEY[key].letter, []).append({"level": level, "msg": msg})


def _wd(days):
    return hadlock.fmt_wd(*hadlock.weeks_to_wd(days / 7))


def _hadlock_median_efw(weeks):
    """Hadlock 1991 median estimated weight for a gestational age (grams)."""
    return math.exp(0.578 + 0.332 * weeks - 0.00354 * weeks * weeks)


def verify(values, repeats=None):
    """values: {slot_key: number}; repeats: {meas: [value_mm, m1, m2, m3]} or None.

    Returns (issues, verified). issues: {slot_letter: [{level, msg}]}, level 'error' or 'warn'.
    verified: {slot_letter: text} for every slot whose value a formula reproduces.
    """
    issues, verified = {}, {}
    ga4 = [values.get(f"{m}_{x}") for m in ("bpd", "hc", "ac", "fl") for x in ("w", "d")]
    hint = ""
    if None not in ga4:  # suggestion only; never auto-filled
        mean = sum(ga4[i] * 7 + ga4[i + 1] for i in range(0, 8, 2)) / 4
        hint = f" (suggestion, not read: ~{_wd(mean)} from BPD/HC/AC/FL ages)"
    for slot in SLOTS:
        if values.get(slot.key) is None:
            _issue(issues, slot.key, "error", "not found" + (hint if slot.key in ("us_w", "us_d") else ""))

    formula_days = {}  # measurement -> age in days implied by its size
    for m in MEASUREMENTS:
        mm, w, d = values.get(f"{m}_mm"), values.get(f"{m}_w"), values.get(f"{m}_d")
        if mm is not None:
            lo, hi = MM_RANGE[m]
            if not lo <= mm <= hi:
                _issue(issues, f"{m}_mm", "error", f"{mm} mm outside {lo}-{hi} (unit mix-up?)")
        if w is not None and not 10 <= w <= 42:
            _issue(issues, f"{m}_w", "error", f"{w} weeks implausible")
        if d is not None and not 0 <= d <= 6:
            _issue(issues, f"{m}_d", "error", f"{d} days must be 0-6")
        if mm is None or not _plausible(m, mm):
            continue
        expect = hadlock.GA_FUNCS[m](mm / 10.0) * 7
        if m in FORMULA_ROWS:
            formula_days[m] = expect
        if None in (w, d):
            continue
        diff = abs(expect - (w * 7 + d))
        if m in FORMULA_ROWS:
            if diff <= MATCH_DAYS:
                for sfx in ("mm", "w", "d"):  # size and age agree through the formula, so both reads are corroborated
                    verified[SLOT_BY_KEY[f"{m}_{sfx}"].letter] = f"matches Hadlock within a day: {mm:g} mm = {_wd(expect)}"
            else:
                level = "error" if diff > ERROR_DAYS else "warn"
                msg = f"GA {w}w{d}d does not match Hadlock {_wd(expect)} for {mm:g} mm (off {diff:.0f} d)"
                for sfx in ("mm", "w", "d"):  # which of the three is wrong is unknown: flag the whole row
                    _issue(issues, f"{m}_{sfx}", level, msg)
        elif diff > GA_TOL_DAYS[m]:
            msg = f"GA {w}w{d}d vs ~{_wd(expect)} expected from size (approximate formula)"
            for sfx in ("mm", "w", "d"):
                _issue(issues, f"{m}_{sfx}", "warn", msg)

    if repeats:
        for m, vals in repeats.items():
            if vals and len(vals) >= 3 and vals[0] is not None:
                reps = [v for v in vals[1:] if v is not None]
                if reps and abs(sum(reps) / len(reps) - vals[0]) > 0.06:
                    _issue(issues, f"{m}_mm", "warn", f"value {vals[0]} != average of repeats {reps}")
                elif reps and vals[0] and max(abs(v - vals[0]) for v in reps) / vals[0] > REPEAT_SPREAD:
                    _issue(issues, f"{m}_mm", "warn", f"sanity: repeats {reps} spread more than {REPEAT_SPREAD:.0%} around {vals[0]}")

    # ultrasound age = mean of the four biometry ages
    us_w, us_d = values.get("us_w"), values.get("us_d")
    mean_days = sum(formula_days[m] for m in FORMULA_ROWS) / 4 if all(m in formula_days for m in FORMULA_ROWS) else None
    if mean_days is not None and us_w is not None and us_d is not None:
        diff = abs(mean_days - (us_w * 7 + us_d))
        if diff <= US_MATCH_DAYS:
            for k in ("us_w", "us_d"):
                verified[SLOT_BY_KEY[k].letter] = f"matches the mean age of BPD/HC/AC/FL ({_wd(mean_days)}) within 1.5 days"
        else:  # amber only: GE averages just the rows ticked in its AUA column, which is not captured
            for k in ("us_w", "us_d"):
                _issue(issues, k, "warn", f"ultrasound age {us_w}w{us_d}d vs {_wd(mean_days)} (mean of BPD/HC/AC/FL ages); "
                       "GE may have averaged fewer rows")

    # EFW from AC / BPD / FL / HC
    efw = values.get("efw_g")
    needed = [values.get(k) for k in ("ac_mm", "bpd_mm", "fl_mm", "hc_mm")]
    ok_sizes = all(_plausible(m, v) for m, v in zip(("ac", "bpd", "fl", "hc"), needed))
    expect = _safe(hadlock.efw_grams, *(v / 10.0 for v in needed)) if ok_sizes else None
    if expect and efw is not None:
        diff = abs(expect - efw)
        if diff <= max(EFW_MATCH_G, EFW_MATCH_FRAC * expect):
            verified[SLOT_BY_KEY["efw_g"].letter] = f"matches Hadlock EFW {expect:.0f} g from AC/BPD/FL/HC (within 0.5%)"
        else:
            level = "error" if diff / expect > EFW_ERROR_FRAC else "warn"
            _issue(issues, "efw_g", level, f"EFW {efw} g does not match Hadlock {expect:.0f} g from AC/BPD/FL/HC (off {diff:.0f} g)")

    # percentiles cannot be derived (see DERIVED): range and tail checks only
    for k in ("efw_pct", "ac_pct"):
        v = values.get(k)
        if v is None:
            continue
        if not 0 <= v <= 100:
            _issue(issues, k, "error", f"{v}% out of range")
        elif v < PCT_TAIL or v > 100 - PCT_TAIL:
            _issue(issues, k, "warn", f"sanity: percentile {v}% is in the extreme tail (under {PCT_TAIL:g} or over {100 - PCT_TAIL:g}); confirm")

    # statistical sanity: outliers. These flag unusual findings, not misreads, so they stay amber and never clear a check mark.
    if len(formula_days) >= 3:
        for m, g in formula_days.items():
            others = statistics.median(v for k, v in formula_days.items() if k != m)
            if abs(g - others) > OUTLIER_DAYS:
                _issue(issues, f"{m}_mm", "warn", f"sanity: {m.upper()} age {_wd(g)} is {abs(g - others):.0f} d "
                       f"{'ahead of' if g > others else 'behind'} the other measurements (median {_wd(others)}); confirm the reading")
    if efw is not None and efw > 0 and mean_days is not None:
        typical = _hadlock_median_efw(mean_days / 7)
        z = math.log(efw / typical) / EFW_SIGMA
        if abs(z) > EFW_Z_LIMIT:
            _issue(issues, "efw_g", "warn", f"sanity: EFW {efw} g is {efw / typical:.2f}x the typical {typical:.0f} g for {_wd(mean_days)}; confirm")

    errored = {l for l, v in issues.items() if any(i["level"] == "error" for i in v)}
    return issues, {l: t for l, t in verified.items() if l not in errored}


def validate(values, repeats=None):
    """Just the issues from `verify`."""
    return verify(values, repeats)[0]
