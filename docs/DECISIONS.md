# Founder decisions and the defaults this build uses

Source: *PCM v2.0 — Unified Framework and PrecisionGate Blueprint (Proposal)*, section "Decisions only the founder can make".
On 10 Dec 2026 the founder delegated the open product choices ("you choose the best; ask me only where you lack data"). Rows marked **Chosen** were settled on that basis. Rows marked **Open** still need the founder or a lawyer. Each default is marked `DEFAULT` in the source where it applies.

| # | Decision | Default used in the build | Where in code |
|---|----------|---------------------------|---------------|
| 1 | Ratify "gate, grade and band" as PCM's scoring model, replacing all v1 formulas (S = 2K + A, the Map's dual pipeline, the Overview's weighted mean) | **Chosen:** gate, grade and band | `pcm/scoring.py` |
| 2 | Name: Precision Care Management or Performance & Compliance Monitoring | **Chosen:** Precision Care Management; product name PrecisionGate, renamed from PrecisionCare OS on 10 Dec 2026 ("Performance & Compliance Monitoring" undersells safety and sounds like an audit tool) | UI, README |
| 3 | Safety weight floors: 30% critical care, 20% wards and support | **Chosen:** as stated | `SAFETY_WEIGHT_FLOOR` |
| 4 | Critical-event deadlines: 24 hours containment, 7 days review | **Chosen:** as stated; a hospital may shorten, never lengthen | `CONTAINMENT_DEADLINE`, `REVIEW_DEADLINE` |
| 5 | ER KPI set, targets and floors | **Open until the pilot:** v2.0 starter set, marked illustrative; the pilot hospital's HOD and quality head ratify | `pcm/seed.py` `ER_KPIS` |
| 6 | Door-to-balloon target: 90 minutes, or a source for 180 | **Chosen:** 90 minutes, the ACC/AHA standard (floor 150) | `ER-01` in seed |
| 7 | Hosting: India-region cloud without patient identifiers, or on-premises | Runs anywhere (SQLite or any SQLAlchemy URL); no patient identifiers stored, only the hospital's case number | `pcm/db.py`, `Entry.case_ref` |
| 8 | Geometric mean for the grade, or the Constitution's additive mean | **Chosen:** geometric, pillar values floored at 0.01 | `geometric_grade` |
| 9 | Assign copyright in the v1 documents and the software to STRATX | **Open (legal):** README names JLF StratX Private Limited, pending legal advice. No open-source licence is granted. | `README.md` |
| 10 | Repository visibility | **Decided 9 Dec 2026: push to the public repository** | — |
| 11 | Prices and pilot fee | As proposed in the v2.0 doc (not used by the software) | — |
| 12 | Whether the Map and Overview are retired or kept as history | Keep as history, marked superseded | — |

## Further defaults introduced by the build (not in the doc's table)

These are engineering choices the pilot should calibrate. None is doctrine.

| Default | Value | Where |
|---------|-------|-------|
| Grade reliable only at or above this data completeness | 80% | `RELIABLE_COMPLETENESS` |
| Band half-width | 2 + (1 − completeness) × 20 + 4 × share of low-trust KPIs + 4 × share of low-volume KPIs | `band()` |
| Parent band half-width | Children combine like independent errors: √Σ(wᵢhᵢ)² / Σwᵢ, at least 1 point | `roll_up()` |
| Verdict tiers | On track 85+, Watch 70–84, Act now under 70 (always icon + word, never colour alone) | `TIERS` |
| Child weight λ when none is set | 1.0 (λ must be positive, per Constitution 13.3) | `roll_up()` |
| Entry is "late" if saved more than 24 h after the end of its day | 24 h | `POST /entries` |
| Unanswered flag reaches the brief after | 72 h | `morning_brief()` |
| Brief length | 5 items for the group CEO, 10 for a director | `morning_brief()` |
| Ranking | Gate status, then shortfall from own targets, then grade | `rank_worst_first()` |

## KPI catalogue (pcm/catalogue.py)

| Item | Status |
|---|---|
| Demo network is fictional ("Nirvaha Health Network", 49 hospitals, ~14,850 beds); no real hospital or site names, so invented scores are never attached to real places | Chosen |
| 49 departments; all 32 NABH 6th-edition organisational KPIs and 18 speciality KPIs mapped to departments, plus guideline (Core) and hospital-set KPIs | Chosen |
| NABH KPI list taken from secondary summaries; verify wording and formulas against the official NABH 6th-edition guidebook before a pilot | Open |
| All targets and floors are illustrative; each hospital's HOD and quality head propose, director approves | Open (set in pilot) |

## Access and AI coordinator (14 Dec 2026)

Founder's rules are implemented as stated. These readings were Claude's, and the founder can change them:

| Item | Reading used | Status |
|---|---|---|
| "The weightage the CEO gives a hospital (70, 80…)" | The hospital's weight in the group score (λ, 100 = standard), plus the hospital's own pillar weights. CEO only. | Assumption, confirm |
| Department weight in the hospital, department pillar weights | Director only | Chosen |
| Who approves HOD requests | Only that hospital's director, not the CEO and not a director with cross-hospital view access | Chosen (founder: "can't be changed by anyone else") |
| Quality head default access | Own hospital (or group, for group quality) | Assumption |
| Staff entry screen | Targets and scores hidden; a value beyond the safety floor shows only "Outside the safe limit, please also report an incident" | Chosen for safety, confirm |
| "Block" | A director or the CEO can block a person from a unit; a block overrides role and grants | Chosen |
| Pop-up questions | Polled every 30 s; questions from CEO, senior leadership or a director are marked "from leadership" | Chosen |
| Coordinator model | Simulated by default; MedGemma 2 E4B on the hospital's own server recommended | Open: hardware cost and legal check of Google's Health AI Developer Foundations terms |
