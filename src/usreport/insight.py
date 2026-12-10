"""Clinical-insight rules: what the reviewed biometry suggests, why, and what the guidelines say to do next.

Decision support for the reviewing physician, not a diagnosis. Design rules, in the spirit of CLAUDE.md:
  * Transparent: every finding lists the criteria it used, each marked met / not met / unknown, plus the values behind it,
    so the physician can check the reasoning instead of trusting a score.
  * Local and deterministic: plain rules over the 23 slots, no model, no network, nothing stored.
  * Never silent about weak inputs: a finding built on a value that still carries a validation flag says so.
  * Advisory only: nothing here changes a value or feeds the Epic typing plan.
  * Honest about scope: the page holds biometry only. Anatomy, fluid, Doppler and history are not seen, and a clean result
    says what was and was not checked.

Thresholds marked GUESS are provisional and need clinical review (same convention as validate.py).
"""
import math

from . import hadlock, knowledge
from .schema import SLOT_BY_KEY
from .validate import verify

DISCORD_DAYS = 14        # GUESS: a row's age this far from the ultrasound age (AUA) is called out (2 weeks)
FL_AC_LOW, FL_AC_HIGH = 20.0, 24.0   # percent; textbook range after ~21 weeks (Hadlock 1983)
FL_AC_MIN_DAYS = 21 * 7
PCT_CONTRA = 0.90        # GUESS: EFW/Hadlock-median above 0.90 cannot sit under the 10th percentile (10th is ~0.75-0.83x); mirror for >90th
ROWS = {"bpd": "BPD", "hc": "HC", "ac": "AC", "fl": "FL", "hl": "HL", "tcd": "Transcerebellar"}


def _wd(days):
    return hadlock.fmt_wd(*divmod(int(round(days)), 7))


def _letters(keys):
    return sorted(SLOT_BY_KEY[k].letter for k in keys)


def redate_threshold_days(aua_days):
    """ACOG CO 700: redate only when the biometric age differs from the dating by more than this, by GA at the scan."""
    w = aua_days // 7
    if w < 9:
        return 5
    if w < 16:
        return 7
    if w < 22:
        return 10
    if w < 28:
        return 14
    return 21


def _ctx_days(context):
    try:
        w, d = int(context.get("clinical_ga_w")), int(context.get("clinical_ga_d") or 0)
    except (TypeError, ValueError, AttributeError):
        return None
    return w * 7 + d if 8 <= w <= 42 and 0 <= d <= 6 else None


class _Report:
    def __init__(self):
        self.findings, self.checks, self.metrics = [], [], []

    def check(self, cid, label, status, why=""):
        self.checks.append(dict(id=cid, label=label, status=status, why=why))

    def finding(self, fid, title, level, summary, criteria, steps, refs, uses, evidence=(), differential=()):
        self.findings.append(dict(id=fid, title=title, level=level, summary=summary, criteria=list(criteria), steps=list(steps),
                                  refs=list(refs), uses=list(uses), evidence=list(evidence), differential=list(differential)))

    def metric(self, label, value, note=""):
        self.metrics.append(dict(label=label, value=value, note=note))


def _crit(text, state):  # state: True met, False not met, None unknown
    return dict(text=text, state="met" if state is True else "unmet" if state is False else "unknown")


def analyze(values, context=None, flagged=()):
    """values: {slot_key: number|None} as the reviewer currently has them. context: optional {clinical_ga_w, clinical_ga_d}.
    flagged: slot letters the UI has highlighted (OCR disagreement, low confidence, validation)."""
    context = context or {}
    r = _Report()
    v = {k: values.get(k) for k in SLOT_BY_KEY}
    issues, _ = verify(v)
    suspect = set(flagged) | {l for l, i in issues.items() if any(x["level"] in ("error", "warn") for x in i)}
    # a field whose only flag is a "sanity:" note (an unusual value, not a misread) is soft: confirm it, not distrust it
    soft = {l for l in suspect if l in issues and all(x["msg"].startswith("sanity:") for x in issues[l])}

    age = {m: (v[f"{m}_w"] * 7 + v[f"{m}_d"]) if v.get(f"{m}_w") is not None and v.get(f"{m}_d") is not None else None
           for m in ROWS}
    aua = (v["us_w"] * 7 + v["us_d"]) if v.get("us_w") is not None and v.get("us_d") is not None else None
    clin = _ctx_days(context)
    efw_pct, ac_pct, efw = v.get("efw_pct"), v.get("ac_pct"), v.get("efw_g")

    # ---- enriched numbers ---------------------------------------------------------------------------------------------
    if aua is not None:
        r.metric("Ultrasound age (AUA)", _wd(aua), "as printed on the page")
        for m in ROWS:
            if age[m] is not None:
                d = age[m] - aua
                r.metric(f"{ROWS[m]} age vs AUA", f"{d:+d} d", f"{_wd(age[m])} printed")
    if efw is not None and aua is not None:
        med = math.exp(0.578 + 0.332 * aua / 7 - 0.00354 * (aua / 7) ** 2)
        r.metric("EFW vs Hadlock median for AUA", f"{efw / med:.2f}x", f"median {med:.0f} g; the page's percentile is what counts clinically")
    fl, ac = v.get("fl_mm"), v.get("ac_mm")
    flac = fl / ac * 100 if fl and ac else None
    if flac is not None:
        r.metric("FL/AC ratio", f"{flac:.1f}%", f"usual {FL_AC_LOW:g}-{FL_AC_HIGH:g}% after 21 weeks")
    if clin is not None and aua is not None:
        r.metric("AUA minus clinical GA", f"{aua - clin:+d} d", f"clinical GA {_wd(clin)} (entered by you)")

    # ---- growth percentiles: SGA / FGR / LGA -------------------------------------------------------------------------
    if efw_pct is None and ac_pct is None:
        r.check("growth", "Growth percentiles (EFW, AC)", "skipped", "no percentile read")
    else:
        efw_lt3, ac_lt3 = efw_pct is not None and efw_pct < 3, ac_pct is not None and ac_pct < 3
        efw_lt10, ac_lt10 = efw_pct is not None and efw_pct < 10, ac_pct is not None and ac_pct < 10
        ev = [f"EFW {efw_pct:g}th percentile" if efw_pct is not None else "EFW percentile not read",
              f"AC {ac_pct:g}th percentile" if ac_pct is not None else "AC percentile not read"]
        if efw_lt3 or ac_lt3:
            r.finding("fgr_severe", "EFW or AC below the 3rd percentile", "notable",
                      "A fetus this small meets the consensus definition of growth restriction on size alone, once dating is secure.",
                      [_crit("EFW <3rd percentile or AC <3rd percentile", True),
                       _crit("Dating confirmed by first-trimester ultrasound or IVF (not on this page)", None),
                       _crit("Umbilical artery Doppler abnormal (not on this page)", None)],
                      ["Confirm the dating basis before calling this growth restriction: biometry that is small only because the "
                       "pregnancy was dated too early looks the same",
                       "Umbilical artery Doppler (and MCA/uterine artery per local protocol); amniotic fluid volume",
                       "Review the anatomic survey for structural anomalies; discuss genetic counseling and infection work-up if "
                       "early-onset or severe or if anomalies are present",
                       "Serial growth and surveillance interval per local protocol (guidelines suggest every 2-4 weeks)"],
                      ["delphi2016", "smfm52", "isuog_sga2020", "acog_pb227"],
                      ["efw_pct", "ac_pct"], ev,
                      ["growth restriction", "constitutionally small fetus", "dating error", "aneuploidy or structural anomaly",
                       "congenital infection"])
        elif efw_lt10 or ac_lt10:
            r.finding("sga", "EFW or AC below the 10th percentile (small for gestational age)", "consider",
                      "Meets the SMFM size criterion for growth restriction; ISUOG calls this SGA until Doppler or serial growth "
                      "separates a constitutionally small fetus from a growth-restricted one.",
                      [_crit("EFW <10th percentile", efw_lt10 if efw_pct is not None else None),
                       _crit("AC <10th percentile", ac_lt10 if ac_pct is not None else None),
                       _crit("Below the 3rd percentile", False),
                       _crit("Umbilical artery Doppler abnormal (not on this page)", None)],
                      ["Confirm dating basis (a small fetus at an LMP-only dating is often a dating issue)",
                       "Umbilical artery Doppler and amniotic fluid volume",
                       "Repeat growth in 2-4 weeks per local protocol; trajectory matters more than one point",
                       "Review the anatomic survey; consider genetic counseling if other findings"],
                      ["smfm52", "isuog_sga2020", "acog_pb227"], ["efw_pct", "ac_pct"], ev,
                      ["constitutionally small", "growth restriction", "dating error"])
        elif (efw_pct is not None and efw_pct > 90):
            big = efw_pct > 97
            r.finding("lga", "EFW above the " + ("97th" if big else "90th") + " percentile (large for gestational age)",
                      "notable" if big else "consider",
                      "Large for gestational age by estimated weight. Ultrasound weight estimates carry wide error at the high end.",
                      [_crit("EFW >90th percentile", True), _crit("EFW >97th percentile", big),
                       _crit("Maternal diabetes status known (not on this page)", None)],
                      ["Check maternal glycemic status (screening result or known diabetes)",
                       "Confirm AC and the other measurements; consider repeat growth in the third trimester",
                       "Weight estimates are least reliable for large fetuses: use as a guide to surveillance, not delivery planning"],
                      ["acog_pb216", "hadlock1985"], ["efw_pct"], ev, ["constitutionally large", "maternal diabetes", "dating error"])
        if r.findings and r.findings[-1]["id"] in ("fgr_severe", "sga", "lga"):
            r.check("growth", "Growth percentiles (EFW, AC)", "finding")
        else:
            r.check("growth", "Growth percentiles (EFW, AC)", "clear", "within 10th-90th percentile")

    # percentile vs weight-for-age contradiction: GE's percentile is measured against the GA entered on the machine (clinical
    # dating), so use the clinical GA you typed in when there is one, else the ultrasound age.
    basis_days = clin if clin is not None else aua
    if efw is not None and efw_pct is not None and basis_days is not None:
        ratio = efw / math.exp(0.578 + 0.332 * basis_days / 7 - 0.00354 * (basis_days / 7) ** 2)
        if (efw_pct < 10 and ratio > PCT_CONTRA) or (efw_pct > 90 and ratio < 2 - PCT_CONTRA):
            which = "clinical GA you entered" if clin is not None else "ultrasound age"
            r.finding("pct_basis", f"EFW percentile does not fit the weight for the {which}", "consider",
                      "The printed percentile is measured against the gestational age entered on the machine, which is not on "
                      "this page. The weight is typical, or on the wrong side of typical, for the " + which + ", so the percentile "
                      "implies a different dating.",
                      [_crit(f"EFW percentile {efw_pct:g} but weight is {ratio:.2f}x the Hadlock median for the {which}", True)],
                      ["Check the GA that was entered on the ultrasound machine against the clinical dating",
                       "Re-read the percentile field against the image"],
                      ["hadlock1991"], ["efw_pct", "efw_g", "us_w", "us_d"])

    # ---- dating --------------------------------------------------------------------------------------------------------
    if clin is None:
        r.check("dating", "Dating concordance", "skipped", "enter the clinical gestational age to run this")
    elif aua is None:
        r.check("dating", "Dating concordance", "skipped", "ultrasound age not read")
    else:
        diff, lim = aua - clin, redate_threshold_days(aua)
        if abs(diff) > lim:
            small = diff < 0
            r.finding("dating", f"Ultrasound age differs from clinical dating by {abs(diff)} days", "consider",
                      f"ACOG redating threshold at this gestational age is more than {lim} days. Redating is for pregnancies without "
                      "reliable early dating: do not redate one already set by first-trimester ultrasound or IVF.",
                      [_crit(f"Difference {abs(diff)} d > {lim} d threshold", True),
                       _crit("Current dating was set by LMP only, or by a late or unreliable scan (not on this page)", None),
                       _crit("Fetus is small for dates, which argues for growth restriction rather than redating", True if small else None)],
                      ["Check how the current due date was established",
                       "If it rests on a reliable early ultrasound or IVF, keep it and interpret the growth percentiles against it",
                       "If it rests on LMP only, redating by this scan is the guideline default, but not when the fetus is small "
                       "and growth restriction is a concern"],
                      ["acog_co700"], ["us_w", "us_d"],
                      [f"AUA {_wd(aua)} vs clinical {_wd(clin)} ({diff:+d} d)"])
        else:
            r.check("dating", "Dating concordance", "clear", f"AUA within {lim} d of the clinical dating ({diff:+d} d)")

    # ---- row-versus-AUA discordance --------------------------------------------------------------------------------------
    def _d(m):
        return None if aua is None or age[m] is None else age[m] - aua

    def disc(cid, label, m, sign, title, summary, differential, steps, refs, extra=()):
        dd = _d(m)
        if dd is None:
            r.check(cid, label, "skipped", f"{ROWS[m]} age or AUA not read")
            return False
        hit = dd <= -DISCORD_DAYS if sign < 0 else dd >= DISCORD_DAYS
        if not hit:
            r.check(cid, label, "clear", f"{ROWS[m]} {dd:+d} d from AUA")
            return False
        r.finding(cid, title, "consider", summary,
                  [_crit(f"{ROWS[m]} age {'behind' if sign < 0 else 'ahead of'} AUA by at least {DISCORD_DAYS} d (provisional threshold)", True),
                   *extra],
                  steps, refs, [f"{m}_mm", f"{m}_w", f"{m}_d", "us_w", "us_d"],
                  [f"{ROWS[m]} {_wd(age[m])} vs AUA {_wd(aua)} ({dd:+d} d)"], differential)
        r.check(cid, label, "finding")
        return True

    re_measure = "Re-measure in the correct plane and compare with the saved image"
    disc("fl_short", "Femur / humerus length", "fl", -1, "Femur shorter than expected for the other measurements",
         "A short femur is a soft marker and can be a normal variant, so look at all long bones before reading anything into it.",
         ["constitutional or familial short stature", "dating error", "growth restriction", "skeletal dysplasia", "aneuploidy marker"],
         [re_measure + " (ossified diaphysis only, no epiphysis)", "Measure every long bone; compare with HC and AC",
          "Look at bone shape, mineralisation, thorax size and hands/feet",
          "Review other markers and offer genetic counseling/screening per ACOG; refer for targeted evaluation if disproportionate "
          "or bowed bones are seen"],
         ["krakow2009", "acog_pb226", "hadlock1983"], [_crit("Other long bones also short (not on this page)", None)])
    if age["fl"] is None or aua is None or age["fl"] - aua > -DISCORD_DAYS:   # HL on its own, only when FL is not already flagged
        disc("hl_short", "Humerus length", "hl", -1, "Humerus shorter than expected for the other measurements",
             "Same reasoning as a short femur.", ["constitutional", "dating error", "growth restriction", "skeletal dysplasia",
                                                    "aneuploidy marker"],
             [re_measure, "Measure the femur and other long bones", "Offer genetic counseling/screening per ACOG if it persists"],
             ["krakow2009", "acog_pb226"])
    disc("hc_small", "Head circumference small", "hc", -1, "Head circumference smaller than expected",
         "Microcephaly is defined against a population reference for gestational age, not against this fetus's other "
         "measurements: this only says the head is behind the body.",
         ["constitutional", "dating error", "growth restriction", "microcephaly (genetic, congenital infection, vascular)"],
         [re_measure, "Read HC against the clinic's reference chart for the AUA (standard deviations below the mean)",
          "Detailed CNS examination; ask about infection exposure (CMV, Zika, toxoplasmosis)",
          "Refer for neurosonography if the head stays small or the CNS looks abnormal"],
         ["isuog_cns2020"])
    disc("hc_large", "Head circumference large", "hc", +1, "Head circumference larger than expected",
         "A large head is a prompt to look at the ventricles and the head shape, which this page does not hold.",
         ["constitutional or familial", "dating error", "ventriculomegaly / hydrocephalus", "dolichocephaly or other head shape variant"],
         [re_measure, "Measure the lateral ventricle atrium (10 mm or more is ventriculomegaly)",
          "Check head shape (cephalic index needs the occipitofrontal diameter)"],
         ["isuog_cns2020"], [_crit("Ventricle atrium measurement (not on this page)", None)])
    if age["bpd"] is not None and age["hc"] is not None and abs(age["bpd"] - age["hc"]) >= DISCORD_DAYS \
            and not any(f["id"] in ("hc_small", "hc_large") for f in r.findings):
        d = age["bpd"] - age["hc"]
        r.finding("bpd_hc", "BPD and HC disagree", "consider",
                  "When BPD and HC point to different ages the head is probably not the usual shape; HC is the steadier estimate.",
                  [_crit(f"BPD and HC ages differ by {abs(d)} d (provisional threshold {DISCORD_DAYS} d)", True)],
                  ["Check the occipitofrontal diameter and cephalic index", "Prefer HC over BPD when dating a fetus with an unusual head shape"],
                  ["hadlock1984"], ["bpd_mm", "bpd_w", "bpd_d", "hc_mm", "hc_w", "hc_d"],
                  [f"BPD {_wd(age['bpd'])} vs HC {_wd(age['hc'])}"], ["head shape variant", "measurement plane error"])
    disc("ac_small", "Abdominal circumference small", "ac", -1, "Abdominal circumference smaller than the other measurements",
         "AC is the measurement most sensitive to growth restriction, because liver size and fat stores show up there first.",
         ["growth restriction (asymmetric)", "dating error", "measurement plane error"],
         [re_measure, "Check the percentile findings above and the FL/AC ratio", "Umbilical artery Doppler and fluid volume"],
         ["smfm52", "hadlock1983"])
    disc("ac_large", "Abdominal circumference large", "ac", +1, "Abdominal circumference larger than the other measurements",
         "A large abdomen is typical of a large fetus but also prompts a look for ascites or organ enlargement.",
         ["macrosomia / maternal diabetes", "measurement plane error", "ascites or organomegaly"],
         [re_measure, "Check maternal glycemic status", "Look at the abdomen for fluid or enlarged organs"],
         ["acog_pb216"])
    disc("tcd_small", "Transcerebellar diameter small", "tcd", -1, "Cerebellum smaller than expected",
         "A small cerebellum is worth a dedicated look at the posterior fossa. The transcerebellar diameter in millimetres is "
         "about the gestational age in weeks between 15 and 25 weeks, so it is a useful second opinion on dating.",
         ["growth restriction", "posterior fossa anomaly (vermian hypoplasia, Dandy-Walker spectrum, Chiari II)", "aneuploidy",
          "measurement plane error"],
         [re_measure + " (axial plane through thalami, cavum septi pellucidi and cerebellum)",
          "Assess the vermis and cisterna magna in the midsagittal view",
          "Refer for neurosonography if the posterior fossa looks abnormal"],
         ["isuog_cns2020"])

    # ---- FL/AC ratio ------------------------------------------------------------------------------------------------------
    if flac is None or aua is None:
        r.check("flac", "FL/AC ratio", "skipped", "FL or AC not read")
    elif aua < FL_AC_MIN_DAYS:
        r.check("flac", "FL/AC ratio", "skipped", "reference applies after about 21 weeks")
    elif flac < FL_AC_LOW or flac > FL_AC_HIGH:
        high = flac > FL_AC_HIGH
        r.finding("flac", f"FL/AC ratio {flac:.1f}% is outside {FL_AC_LOW:g}-{FL_AC_HIGH:g}%", "consider",
                  "The ratio does not depend on gestational age, so it holds up even if dating is uncertain. "
                  + ("A high ratio fits a small abdomen (asymmetric growth restriction)." if high else
                     "A low ratio fits a large abdomen relative to the femur."),
                  [_crit(f"FL/AC {'>' if high else '<'} {FL_AC_HIGH if high else FL_AC_LOW:g}%", True)],
                  ["Compare with the AC and EFW percentiles", "Umbilical artery Doppler if the ratio is high" if high else
                   "Check maternal glycemic status if the ratio is low"],
                  ["hadlock1983"], ["fl_mm", "ac_mm"], [f"FL {fl:g} mm / AC {ac:g} mm"],
                  ["asymmetric growth restriction"] if high else ["macrosomia", "short femur"])
        r.check("flac", "FL/AC ratio", "finding")
    else:
        r.check("flac", "FL/AC ratio", "clear", f"{flac:.1f}%")

    # ---- caveats on weak inputs ------------------------------------------------------------------------------------------
    for f in r.findings:
        weak = _letters(k for k in f["uses"] if SLOT_BY_KEY[k].letter in suspect - soft)
        mild = _letters(k for k in f["uses"] if SLOT_BY_KEY[k].letter in soft)
        f["caveat"] = (f"Built on field(s) {', '.join(weak)} that still carry a flag. Resolve the flag before relying on this."
                       if weak else f"Field(s) {', '.join(mild)} are unusual values, not misreads: confirm them against the image."
                       if mild else "")
        f.pop("uses")
        f["refs"] = [dict(id=i, cite=knowledge.REFERENCES[i]["cite"], claim=knowledge.REFERENCES[i]["claim"],
                          verified=knowledge.REFERENCES[i]["verified"], url=knowledge.pubmed_url(i)) for i in f["refs"]]
    order = {"notable": 0, "consider": 1}
    r.findings.sort(key=lambda f: order[f["level"]])
    missing = [] if clin is not None else ["Clinical gestational age on the scan date, to check dating and the percentile basis"]
    return dict(findings=r.findings, checks=r.checks, metrics=r.metrics, missing=missing,
                not_on_page=knowledge.NOT_ON_THIS_PAGE, limits=knowledge.LIMITS,
                refs_unverified=any(not x["verified"] for f in r.findings for x in f["refs"]),
                input_flags=sorted(suspect))
