import pytest

from usreport import demo
from usreport.insight import analyze
from usreport.validate import validate


@pytest.mark.parametrize("sid", list(demo.SCENARIOS))
def test_scenario_page_is_clean_and_panel_says_what_it_should(sid):
    sc = demo.SCENARIOS[sid]
    _, truth, meta = demo.make(sid)
    flags = validate(truth["values"], truth["repeats"])             # the audience should see the clinical layer, not misread alarms
    assert not [i for v in flags.values() for i in v if i["level"] == "error"]
    assert set(flags) <= {"V", "W"} and all("extreme tail" in i["msg"] for v in flags.values() for i in v)
    got = {f["id"] for f in analyze(truth["values"], meta["context"])["findings"]}
    assert got == sc["expect"], (sid, got)


def test_scenarios_are_deterministic_and_survive_the_ocr_round_trip():
    from usreport.extract import compare, extract
    img, truth, _ = demo.make("sga")
    assert demo.make("sga")[1]["values"] == truth["values"]
    assert all(compare(extract(img)["values"], truth["values"]).values())


def test_demo_endpoints_and_switch(monkeypatch):
    from fastapi.testclient import TestClient
    from usreport import server
    c = TestClient(server.app)
    assert {x["id"] for x in c.get("/api/demo").json()} == set(demo.SCENARIOS)
    r = c.post("/api/demo/short_femur").json()
    assert r["demo"]["context"]["clinical_ga_w"] == 20 and r["values"]["fl_mm"]
    assert c.post("/api/demo/nope").status_code == 400
    monkeypatch.setattr(server, "INSIGHT", False)
    assert c.get("/api/demo").status_code == 404
