"""Demo scenarios for the clinical-insight panel (demo branch only). All data is invented.

Each scenario renders a full synthetic GE-style page, so the whole pipeline is on show: screen read, second-engine check,
formula checks, then the insight panel. Offsets are in days from the scenario's true age and are kept under the 21-day
misread threshold in validate.py, so the page raises no error flags (only the amber extreme-tail percentile note, which is
correct): what the audience sees is the clinical layer. Percentiles carry a decimal because GE prints one.
`expect` is what the panel should say; tests/test_demo.py holds it to that.
"""
import random

from . import synth

SCENARIOS = {
    "typical": dict(
        title="Typical growth", days=143, offsets={}, pct={"efw": 52.4, "ac": 47.8},
        pitch="Every number agrees with every other. The panel says what it checked and finds nothing, instead of inventing a concern.",
        expect=set()),
    "sga": dict(
        title="Small abdomen, EFW 5th percentile", days=154, offsets={"ac": -19, "fl": -2, "bpd": -2}, pct={"efw": 5.4, "ac": 6.2},
        context=dict(clinical_ga_w=22, clinical_ga_d=1),
        pitch="Small for gestational age. Shows the criteria with check marks, the Doppler it cannot see, and the guideline next steps. "
              "The FL/AC ratio backs up the small abdomen without depending on dating.",
        expect={"sga", "flac"}),
    "fgr_severe": dict(
        title="Severe: AC and EFW under the 3rd percentile", days=161, offsets={"ac": -20, "fl": -6, "bpd": -3}, pct={"efw": 2.1, "ac": 1.6},
        context=dict(clinical_ga_w=23, clinical_ga_d=0),
        pitch="The red tier. Consensus criteria are met on size alone, and the first step offered is to confirm how the pregnancy was dated.",
        expect={"fgr_severe", "flac"}),
    "lga": dict(
        title="Large for gestational age", days=154, offsets={"bpd": 14, "hc": 14, "fl": 12, "hl": 12, "ac": 26, "tcd": 12}, pct={"efw": 96.3, "ac": 96.8},
        context=dict(clinical_ga_w=22, clinical_ga_d=1),
        pitch="The other direction: EFW over the 90th percentile. A large fetus by LMP dating is also a dating question, so the panel raises both, with the caution that weight estimates are least reliable in large fetuses.",
        expect={"lga", "dating", "flac"}),
    "short_femur": dict(
        title="Short femur and humerus", days=140, offsets={"fl": -19, "hl": -19}, pct={"efw": 38.2, "ac": 50.4},
        context=dict(clinical_ga_w=20, clinical_ga_d=0),
        pitch="A soft marker. Shows the differential (variant, dating, growth, skeletal dysplasia, aneuploidy) and the cited next steps.",
        expect={"fl_short"}),
    "head_cerebellum": dict(
        title="Small head and cerebellum", days=140, offsets={"hc": -19, "tcd": -19}, pct={"efw": 40.6, "ac": 50.4},
        context=dict(clinical_ga_w=20, clinical_ga_d=0),
        pitch="Two related measurements pointing the same way, with the neurosonography referral logic from the ISUOG CNS guideline.",
        expect={"hc_small", "tcd_small"}),
    "dating": dict(
        title="Biometry three weeks ahead of the due date", days=168, offsets={}, pct={"efw": 50.2, "ac": 49.6},
        context=dict(clinical_ga_w=21, clinical_ga_d=0),
        pitch="Uses the clinical GA you type in. ACOG's redating threshold is exceeded, and the panel says when redating is and is not appropriate.",
        expect={"dating"}),
}


def listing():
    return [dict(id=k, title=v["title"]) for k, v in SCENARIOS.items()]


def make(scenario_id, unit="mm", seed=1):
    """(image, truth, meta). Same id and seed always give the same page."""
    sc = SCENARIOS[scenario_id]
    rng = random.Random(seed)
    truth, disp = synth.generate_record(rng, unit, sc)
    img = synth.render(disp, rng)
    truth.update(seed=seed, photo=False, severity=0)
    return img, truth, dict(id=scenario_id, title=sc["title"], pitch=sc["pitch"], context=sc.get("context") or {})
