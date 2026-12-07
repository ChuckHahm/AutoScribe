# Derived values and how they are checked

Of the 23 Epic slots, 17 can be reproduced from other slots by a formula. The checker (`src/usreport/validate.py`)
recomputes them from the measurements actually read, compares, and marks the result in the **Check** column.

| Mark | Meaning | Where it shows |
|---|---|---|
| ✓ (green) | A formula reproduces this value from the other numbers on the page | derived slots **and** the measurement behind them |
| red | A formula mismatch big enough that something is certainly misread | the whole row (size, weeks, days), because the formula cannot say which of the three is wrong |
| amber | A small mismatch, an engine disagreement, or a statistical outlier worth a second look | the field |

A ✓ is removed from any field the two OCR engines disagree on.

## Which slots are derived

| Slots | Derived from | Formula | Trust |
|---|---|---|---|
| BPD, HC, AC, FL: weeks and days (B,C E,F H,I K,L) | its own mm value | Hadlock age | **Verified**: on the one real report the formula was within 0.41 day of GE for all four |
| Ultrasound age weeks/days (S,T) | the four ages | mean of BPD/HC/AC/FL ages | Verified in form; GE may average only the rows ticked in its AUA column, so a mismatch is amber only |
| EFW grams (U) | AC, BPD, FL, HC | Hadlock 4-parameter | **Verified**: real report residual 0.04 g (0.01%) |
| HL and Transcerebellar: weeks/days (N,O Q,R) | its own mm value | Jeanty / Hill, **approximated** here | Not reliable: HL was 5.7 days off GE on the real report. Never gets a ✓; amber only if over 10 days off. Exact formulas would fix this |
| EFW percentile, AC percentile (V, W) | GE's growth percentile (GP) | needs the clinical dating, which is not among the 23 slots | **Not derivable.** On the real report EFW 308 g is at the Hadlock median for its age, yet GE prints 13.7% |
| The six mm values (A D G J M P) | read directly | none | They get a ✓ only through their age: size and age agree |

## Tiers

| Check | ✓ match | amber | red |
|---|---|---|---|
| Age vs size (BPD/HC/AC/FL) | within 1 day | 1 to 3 days off | more than 3 days off |
| Ultrasound age vs mean of four | within 1.5 days | beyond that | never |
| EFW vs Hadlock | within 1.5 g or 0.5% | up to 4% off | over 4% off |
| Percentile | | under 3 or over 97 (extreme tail) | outside 0-100 |

Existing range checks still apply (mm bounds, weeks 10-42, days 0-6, repeat averages).

## What a ✓ does and does not mean

A ✓ says the values are **consistent with each other** through the formula to within about a day. It does not certify
the last digits. A one-day age slip or an error of roughly 0.4-1.7 mm (smallest for FL, largest for HC and AC) moves the
formula age by less than the tolerance and still earns a ✓. The reviewer still checks the image. On degraded photos
read by Tesseract alone, 1.1% of ✓ marks (12 of 1,055) sat on a wrong value; every one was such a small slip.

## Statistical sanity checks (amber only)

These flag unusual findings, not misreads, so they never remove a ✓ and never turn a field red. **Every threshold
here is a guess that needs clinical review**; none comes from the one real report.

| Check | Rule | Evidence for the threshold |
|---|---|---|
| Biometry outlier | a BPD/HC/AC/FL age 21 or more days from the median of the other rows | On 2,000 correct synthetic records: 14 d flagged 7.6%, 18 d 1.7%, **21 d 0.95%**, 28 d 0.1%. The generator's scatter (SD 5 d) is itself a guess |
| EFW for age | EFW more than 3 SD from the Hadlock-1991 median for the ultrasound age, with SD of ln(EFW) = 0.15 (a guess) | 0 false alarms on 2,000 correct synthetic records |
| Percentile tail | under 3 or over 97 | |
| Repeat spread | a repeat measurement more than 5% from the others | |

## Open questions for the reviewer

- Are 21 days (age outlier), 3 SD (EFW) and the 3rd/97th percentile tails the right alarm levels clinically?
- Which rows does GE average for GA(AUA)? (If the AUA tick boxes were read, the ultrasound age could be checked exactly.)
- Exact formulas for Jeanty HL and Hill transcerebellar age, so those rows can earn a ✓.
- Which dating does GE's growth percentile use? (If the clinical GA were an input, the percentiles could be checked.)
