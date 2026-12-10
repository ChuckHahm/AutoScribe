"""Curated, local reference library behind the clinical-insight panel (insight.py).

No network: the app never looks anything up. Everything the panel can cite is in this file, so a clinician can read,
correct and sign off the whole library in one place.

STATUS OF THIS CONTENT: drafted by the developer from memory of the published guidelines, NOT yet checked by a clinician
or librarian. Every reference carries verified=False until someone confirms the citation and that the guideline says what
the panel attributes to it; the UI shows a banner while any cited reference is unverified. Thresholds marked GUESS in
insight.py are provisional and need clinical review.
"""
from urllib.parse import quote_plus

# id -> citation. `verified` flips to True only after a human has checked the citation against the source.
REFERENCES = {
    "acog_co700": dict(
        cite="ACOG Committee Opinion No. 700: Methods for Estimating the Due Date. Obstet Gynecol 2017;129:e150-e154.",
        claim="Redating thresholds by gestational age at the scan; do not redate a well-dated pregnancy.", verified=False),
    "acog_pb227": dict(
        cite="ACOG Practice Bulletin No. 227: Fetal Growth Restriction. Obstet Gynecol 2021;137:e16-e28.",
        claim="FGR/SGA definitions and surveillance.", verified=False),
    "smfm52": dict(
        cite="Martins JG, Biggio JR, Abuhamad A; SMFM. Consult Series #52: Diagnosis and management of fetal growth restriction. "
             "Am J Obstet Gynecol 2020;223:B2-B17.",
        claim="FGR = EFW or AC <10th percentile; umbilical artery Doppler assessment; serial growth.", verified=False),
    "delphi2016": dict(
        cite="Gordijn SJ, et al. Consensus definition of fetal growth restriction: a Delphi procedure. "
             "Ultrasound Obstet Gynecol 2016;48:333-339.",
        claim="EFW or AC <3rd percentile alone defines FGR; otherwise combined with Doppler criteria.", verified=False),
    "isuog_sga2020": dict(
        cite="Lees CC, et al. ISUOG Practice Guidelines: diagnosis and management of small-for-gestational-age fetus and "
             "fetal growth restriction. Ultrasound Obstet Gynecol 2020;56:298-312.",
        claim="Work-up and surveillance of SGA/FGR.", verified=False),
    "acog_pb216": dict(
        cite="ACOG Practice Bulletin No. 216: Macrosomia. Obstet Gynecol 2020;135:e18-e35.",
        claim="Definition, risk factors and limits of ultrasound weight estimation for large fetuses.", verified=False),
    "hadlock1991": dict(
        cite="Hadlock FP, Harrist RB, Martinez-Poyer J. In utero analysis of fetal growth: a sonographic weight standard. "
             "Radiology 1991;181:129-133.",
        claim="Reference weight-for-age used for the EFW ratio shown here.", verified=False),
    "hadlock1985": dict(
        cite="Hadlock FP, et al. Estimation of fetal weight with the use of head, body, and femur measurements: a prospective "
             "study. Am J Obstet Gynecol 1985;151:333-337.",
        claim="Four-parameter EFW formula.", verified=False),
    "hadlock1984": dict(
        cite="Hadlock FP, et al. Estimating fetal age: computer-assisted analysis of multiple fetal growth parameters. "
             "Radiology 1984;152:497-501.",
        claim="Biometry-to-age formulas (BPD, HC, AC, FL).", verified=False),
    "hadlock1983": dict(
        cite="Hadlock FP, et al. A date-independent predictor of intrauterine growth retardation: femur length/abdominal "
             "circumference ratio. AJR 1983;141:979-984.",
        claim="FL/AC about 22% (20-24%) after ~21 weeks; high suggests a small abdomen, low a large abdomen.", verified=False),
    "isuog_cns2020": dict(
        cite="Paladini D, et al. ISUOG Practice Guidelines (updated): sonographic examination of the fetal central nervous "
             "system. Part 1: performance of screening examination and indications for targeted neurosonography. "
             "Ultrasound Obstet Gynecol 2020;56:476-484.",
        claim="Head and posterior fossa assessment; when to refer for neurosonography.", verified=False),
    "acog_pb226": dict(
        cite="ACOG Practice Bulletin No. 226: Screening for Fetal Chromosomal Abnormalities. Obstet Gynecol 2020;136:e48-e69.",
        claim="Ultrasound markers and the offer of screening or diagnostic testing.", verified=False),
    "krakow2009": dict(
        cite="Krakow D, Lachman RS, Rimoin DL. Guidelines for the prenatal diagnosis of fetal skeletal dysplasias. "
             "Genet Med 2009;11:127-133.",
        claim="Approach to a fetus with short long bones.", verified=False),
    "aium2018": dict(
        cite="AIUM-ACR-ACOG-SMFM-SRU Practice Parameter for the Performance of Standard Diagnostic Obstetric Ultrasound "
             "Examinations. J Ultrasound Med 2018;37:E13-E24.",
        claim="Elements of the standard second-trimester examination.", verified=False),
}

# What a standard second-trimester examination includes that this page does not carry (AIUM practice parameter).
NOT_ON_THIS_PAGE = [
    "Fetal number, presentation, cardiac activity",
    "Amniotic fluid volume (AFI or deepest pocket)",
    "Placental location and relationship to the internal os; cord insertion; 3-vessel cord",
    "Cervical length, where indicated",
    "Anatomic survey: head (ventricles, cerebellum, cisterna magna, CSP), face/lip, spine, four-chamber heart and outflow tracts, "
    "stomach, kidneys, bladder, abdominal wall, limbs",
    "Umbilical artery Doppler (needed to classify FGR vs SGA)",
    "Occipitofrontal diameter (cephalic index) and the HC/AC and nuchal measurements",
    "Maternal factors: age, diabetes, hypertension, BMI, infection exposure, prior growth restriction; how the pregnancy was dated",
]

LIMITS = ("Decision support from the biometry on this page only. It is not a diagnosis, it cannot see anatomy, fluid, Doppler or "
          "history, and a clean result does not exclude an anomaly. Every threshold marked provisional needs clinical review.")


def pubmed_url(ref_id):
    """A PubMed search the reviewer can open on purpose. Built from the public citation title only (no patient data)."""
    return "https://pubmed.ncbi.nlm.nih.gov/?term=" + quote_plus(REFERENCES[ref_id]["cite"])
