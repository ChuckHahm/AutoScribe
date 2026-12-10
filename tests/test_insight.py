from usreport import hadlock
from usreport.insight import analyze, redate_threshold_days
from usreport.knowledge import REFERENCES


def page(weeks=20.0, **over):
    """A self-consistent page at `weeks` (Hadlock medians), then overrides."""
    v = {}
    for m, f in (("bpd", hadlock.ga_bpd), ("hc", hadlock.ga_hc), ("ac", hadlock.ga_ac), ("fl", hadlock.ga_fl)):
        mm = hadlock.invert(f, weeks, hi=40.0) * 10
        v[f"{m}_mm"] = round(mm, 1)
    for m in ("bpd", "hc", "ac", "fl", "hl", "tcd", "us"):
        w, d = divmod(round(weeks * 7), 7)
        v[f"{m}_w"], v[f"{m}_d"] = w, d
    v["hl_mm"], v["tcd_mm"] = round(weeks * 1.5, 1), round(weeks, 1)
    v["efw_g"] = round(hadlock.efw_grams(v["ac_mm"] / 10, v["bpd_mm"] / 10, v["fl_mm"] / 10, v["hc_mm"] / 10))
    v["efw_pct"], v["ac_pct"] = 50.0, 50.0
    v.update(over)
    return v


def ids(o):
    return {f["id"] for f in o["findings"]}


def test_typical_page_has_no_findings_and_says_what_was_checked():
    o = analyze(page())
    assert ids(o) == set()
    assert {c["id"] for c in o["checks"]} >= {"growth", "dating", "fl_short", "tcd_small"}
    assert next(c for c in o["checks"] if c["id"] == "dating")["status"] == "skipped"   # no clinical GA entered
    assert o["missing"]


def test_percentile_rules():
    assert "sga" in ids(analyze(page(efw_pct=7.0)))
    assert "fgr_severe" in ids(analyze(page(ac_pct=2.0)))
    big = analyze(page(efw_pct=98.0))
    assert "lga" in ids(big) and big["findings"][0]["level"] == "notable"
    assert ids(analyze(page(efw_pct=10.0))) == set()       # boundary: 10th is not below the 10th


def test_discordant_femur_gets_criteria_steps_and_references():
    v = page()
    v["fl_w"], v["fl_d"] = 17, 6                           # about two weeks behind the 20w AUA
    o = analyze(v)
    f = next(f for f in o["findings"] if f["id"] == "fl_short")
    assert f["steps"] and f["criteria"] and f["differential"]
    assert all(r["id"] in REFERENCES for r in f["refs"])
    assert "fl_short" not in ids(analyze(page()))


def test_dating_uses_acog_thresholds():
    assert [redate_threshold_days(w * 7) for w in (8, 12, 15, 18, 24, 30)] == [5, 7, 7, 10, 14, 21]
    o = analyze(page(), {"clinical_ga_w": 18, "clinical_ga_d": 0})      # 20w vs 18w = 14 d > 10 d
    assert "dating" in ids(o)
    assert "dating" not in ids(analyze(page(), {"clinical_ga_w": 19, "clinical_ga_d": 4}))   # 3 d
    assert not analyze(page(), {"clinical_ga_w": "x"})["findings"]      # garbage context is ignored, never raises


def test_percentile_vs_weight_contradiction():
    assert "pct_basis" in ids(analyze(page(efw_pct=5.0)))   # median weight for age cannot be the 5th percentile


def test_findings_built_on_flagged_fields_carry_a_caveat():
    o = analyze(page(efw_pct=7.0), flagged=["V"])
    f = next(f for f in o["findings"] if f["id"] == "sga")
    assert "V" in f["caveat"]
    assert not next(f for f in analyze(page(efw_pct=7.0))["findings"] if f["id"] == "sga")["caveat"]


def test_missing_values_never_raise():
    assert analyze({})["findings"] == []
    assert analyze({"efw_pct": 5.0})["findings"]


def test_api_endpoint_and_switch(monkeypatch):
    from fastapi.testclient import TestClient
    from usreport import server
    c = TestClient(server.app)
    r = c.post("/api/insight", json={"values": page(efw_pct=7.0), "flagged": []})
    assert r.status_code == 200 and "sga" in {f["id"] for f in r.json()["findings"]}
    monkeypatch.setattr(server, "INSIGHT", False)
    assert c.post("/api/insight", json={"values": {}}).status_code == 404
