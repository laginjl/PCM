# Founder decisions and the defaults this build uses

Source: *PCM v2.0 — Unified Framework and PrecisionCare OS Blueprint (Proposal)*, section "Decisions only the founder can make".
Every row is a **proposal** until the founder ratifies it. The code uses the default shown, and each default is marked `DEFAULT` in the source where it applies.

| # | Decision | Default used in the build | Where in code |
|---|----------|---------------------------|---------------|
| 1 | Ratify "gate, grade and band" as PCM's scoring model, replacing all v1 formulas (S = 2K + A, the Map's dual pipeline, the Overview's weighted mean) | Gate, grade and band | `pcm/scoring.py` |
| 2 | Name: Precision Care Management or Performance & Compliance Monitoring | Precision Care Management; product name PrecisionCare OS | UI, README |
| 3 | Safety weight floors: 30% critical care, 20% wards and support | As stated | `SAFETY_WEIGHT_FLOOR` |
| 4 | Critical-event deadlines: 24 hours containment, 7 days review | As stated | `CONTAINMENT_DEADLINE`, `REVIEW_DEADLINE` |
| 5 | ER KPI set, targets and floors | v2.0 starter set, marked illustrative | `pcm/seed.py` `ER_KPIS` |
| 6 | Door-to-balloon target: 90 minutes, or a source for 180 | 90 (floor 150) | `ER-01` in seed |
| 7 | Hosting: India-region cloud without patient identifiers, or on-premises | Runs anywhere (SQLite or any SQLAlchemy URL); no patient identifiers stored, only the hospital's case number | `pcm/db.py`, `Entry.case_ref` |
| 8 | Geometric mean for the grade, or the Constitution's additive mean | Geometric, pillar values floored at 0.01 | `geometric_grade` |
| 9 | Assign copyright in the v1 documents and the software to STRATX | README names JLF StratX Private Limited, pending legal advice. No open-source licence is granted. | `README.md` |
| 10 | Repository visibility | **Decided 9 Dec 2026: push to the public repository** | — |
| 11 | Prices and pilot fee | As proposed in the v2.0 doc (not used by the software) | — |
| 12 | Whether the Map and Overview are retired or kept as history | Keep as history, marked superseded | — |

## Further defaults introduced by the build (not in the doc's table)

These are engineering choices the pilot should calibrate. None is doctrine.

| Default | Value | Where |
|---------|-------|-------|
| Grade reliable only at or above this data completeness | 80% | `RELIABLE_COMPLETENESS` |
| Band half-width | 2 + (1 − completeness) × 20 + 4 × share of low-trust KPIs + 4 × share of low-volume KPIs | `band()` |
| Parent band half-width | Mean of child half-widths | `roll_up()` |
| Child weight λ when none is set | 1.0 (λ must be positive, per Constitution 13.3) | `roll_up()` |
| Entry is "late" if saved more than 24 h after the end of its day | 24 h | `POST /entries` |
| Unanswered flag reaches the brief after | 72 h | `morning_brief()` |
| Brief length | 5 items for the group CEO, 10 for a director | `morning_brief()` |
| Ranking | Gate status, then shortfall from own targets, then grade | `rank_worst_first()` |
