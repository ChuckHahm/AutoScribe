"""Formula-derived values: which slots are derived, what earns a check mark, what is red, what is amber, and the
statistical sanity checks. Synthetic data, plus the measurements of the one real report (no patient data)."""
import pytest

from usreport import hadlock
from usreport.schema import SLOT_BY_KEY, SLOTS
from usreport.synth import make_sample
from usreport.validate import DERIVED, verify

L = lambda k: SLOT_BY_KEY[k].letter
# slots a formula can confirm: the four Hadlock rows (size + age), ultrasound age, EFW
VERIFIABLE = {L(f"{m}_{x}") for m in ("bpd", "hc", "ac", "fl") for x in ("mm", "w", "d")} | {L("us_w"), L("us_d"), L("efw_g")}

REAL = dict(bpd_mm=45.04, bpd_w=19, bpd_d=4, hc_mm=169.62, hc_w=19, hc_d=4, ac_mm=147.83, ac_w=20, ac_d=0,
            fl_mm=30.18, fl_w=19, fl_d=2, hl_mm=30.67, hl_w=20, hl_d=1, tcd_mm=21.19, efw_g=308, efw_pct=13.7, ac_pct=31.6)


def _truth(seed=1, unit="mm"):
    return make_sample(seed, unit, False, 0)[1]


def _level(issues, key):
    return {i["level"] for i in issues.get(L(key), [])}


def test_every_slot_is_classified_exactly_once():
    derived = [k for d in DERIVED for k in d["outputs"]]
    assert len(derived) == len(set(derived))
    direct = {s.key for s in SLOTS if s.kind == "mm"}
    assert set(derived) | direct == {s.key for s in SLOTS} and not set(derived) & direct
    assert {d["status"] for d in DERIVED} == {"verified", "approximate", "not derivable"}


@pytest.mark.parametrize("unit", ["mm", "cm"])
def test_correct_records_are_confirmed_and_raise_no_flag(unit):
    for seed in range(40):
        t = _truth(seed, unit)
        issues, ok = verify(t["values"], t["repeats"])
        assert issues == {}, (seed, issues)
        assert set(ok) == VERIFIABLE, (seed, VERIFIABLE ^ set(ok))  # HL, transcerebellar, percentiles never get a mark


def test_real_report_values_are_confirmed():
    issues, ok = verify(REAL)
    assert set(ok) >= VERIFIABLE - {L("us_w"), L("us_d")}  # no ultrasound age in the values read off the real report
    assert L("efw_g") in ok
    # nothing but "not found" for the fields that report does not include; HL's 5.7-day gap to our approximation is inside its 10-day tolerance
    assert all(i["msg"].startswith("not found") for v in issues.values() for i in v)


def test_wrong_age_digit_is_red_and_not_confirmed():
    t = _truth(1)["values"]
    issues, ok = verify(dict(t, ac_d=(t["ac_d"] + 4) % 7))  # a 4-day misread (6 for 2 was a silent error in the benchmark)
    for k in ("ac_mm", "ac_w", "ac_d"):
        assert _level(issues, k) == {"error"} and L(k) not in ok
    assert L("bpd_mm") in ok  # the other rows stay confirmed


def test_small_gap_is_amber_not_red():
    t = _truth(1)["values"]
    issues, ok = verify(dict(t, ac_d=t["ac_d"] + 2 if t["ac_d"] <= 4 else t["ac_d"] - 2))  # 2 days off
    assert _level(issues, "ac_d") == {"warn"} and L("ac_d") not in ok


def test_efw_tiers():
    t = _truth(1)["values"]
    assert L("efw_g") in verify(dict(t, efw_g=t["efw_g"] + 1))[1]  # rounding
    issues, ok = verify(dict(t, efw_g=t["efw_g"] + 3))  # digit slip, 448 vs 445 style (~1%)
    assert _level(issues, "efw_g") == {"warn"} and L("efw_g") not in ok
    issues, ok = verify(dict(t, efw_g=round(t["efw_g"] * 1.10)))
    assert _level(issues, "efw_g") == {"error"} and L("efw_g") not in ok


def test_ultrasound_age_mismatch_is_amber_only():
    t = _truth(1)["values"]  # GE may average fewer rows, so this is never red
    issues, ok = verify(dict(t, us_w=t["us_w"] + 1))
    assert _level(issues, "us_w") == {"warn"} and L("us_w") not in ok


def test_hl_and_transcerebellar_never_get_a_mark():
    t = _truth(1)["values"]
    ok = verify(t)[1]
    assert not {L(k) for k in ("hl_mm", "hl_w", "hl_d", "tcd_mm", "tcd_w", "tcd_d")} & set(ok)
    bad = dict(t, hl_w=t["hl_w"] + 3)  # grossly off even for an approximation
    assert _level(verify(bad)[0], "hl_w") == {"warn"}


def test_percentiles_cannot_be_confirmed_only_sanity_checked():
    t = _truth(1)["values"]
    assert {L("efw_pct"), L("ac_pct")} & set(verify(t)[1]) == set()
    assert _level(verify(dict(t, ac_pct=99.2))[0], "ac_pct") == {"warn"}
    assert _level(verify(dict(t, efw_pct=1.4))[0], "efw_pct") == {"warn"}
    assert _level(verify(dict(t, ac_pct=140))[0], "ac_pct") == {"error"}
    assert verify(dict(t, ac_pct=50.0))[0] == {}


def test_outlier_measurement_is_flagged_but_stays_confirmed():
    """An AC 28 days behind the others is a finding, not a misread: amber, and the reading is still consistent."""
    t = dict(_truth(1)["values"])
    behind = (t["bpd_w"] * 7 + t["bpd_d"]) - 28
    t["ac_mm"] = round(hadlock.invert(hadlock.ga_ac, behind / 7, hi=40) * 10, 2)
    t["ac_w"], t["ac_d"] = hadlock.weeks_to_wd(hadlock.ga_ac(t["ac_mm"] / 10))
    issues, ok = verify(t)
    assert any(i["msg"].startswith("sanity:") and "behind" in i["msg"] for i in issues[L("ac_mm")])
    assert L("ac_w") in ok  # size and age agree


def test_extreme_efw_for_age_is_flagged():
    t = _truth(1)["values"]
    issues, _ = verify(dict(t, efw_g=t["efw_g"] * 3))
    assert any(i["msg"].startswith("sanity:") for i in issues[L("efw_g")])


def test_garbage_never_raises():
    t = _truth(1)["values"]
    verify(dict(t, hc_mm=1e30, ac_mm=-5, fl_mm=0, efw_g=0, us_w=None, bpd_d=None))
    verify({})


def test_extract_returns_confirmed_fields():
    from usreport.extract import extract
    img, truth = make_sample(1, "mm", False, 0)
    r = extract(img)
    assert set(r["verified"]) <= VERIFIABLE and len(r["verified"]) >= 12  # most of a clean page is confirmed by formula
