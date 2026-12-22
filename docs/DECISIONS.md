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

## Permissions (decided 12 Dec 2026)

The full table is in the README ("Permissions") and in `pcm/permissions.py`. These rows were product choices; the founder confirmed each as recommended.

| Decision | Chosen | Why | Where |
|---|---|---|---|
| Who may report an incident | Every role except the auditor | Open reporting supports a safety culture | `ALLOWED["incident.report"]` |
| May the group CEO record containment or review of a critical event? | No: HOD, quality head and hospital director only | These are operational steps, taken close to the event | `ALLOWED["incident.step"]` |
| Who may advance a corrective action | Its owner, or the HOD, quality head or hospital director | The owner does the work; managers can move it on | `can()`, `action.advance` |
| The auditor | Read-only: no write action at all | The role is defined as read-only | `ALLOWED` (checked at import) |
| Audit log scope | Group-level users see everything; hospital-level users see their hospital and its departments | Least privilege | `audit_rows()` |

Engineering choices made with it:

| Default | Value | Where |
|---|---|---|
| CSRF defence | Refuse non-GET requests whose `Origin` or `Referer` is another site, plus a `SameSite=strict` session cookie. Per-form tokens were not added: for a single-origin app the origin check is an accepted defence and much simpler. Revisit if the app is hosted beside other sites on a shared parent domain | `same_origin()` |
| Session key | Required (32+ characters) unless `PCM_ENV=dev` | `session_secret()` |

## Database migrations (decided 12 Dec 2026)

Confirmed by the founder as recommended. Rules for writing migrations are in `docs/MIGRATIONS.md`.

| Decision | Chosen | Why | Where |
|---|---|---|---|
| How the schema is built and changed | Alembic migrations only; no `create_all` anywhere in the app or seeds | A pilot database must be changed in place, never rebuilt | `pcm/migrations/` |
| Startup on an out-of-date database | Refuse to start, with a message saying what to run; never upgrade automatically | Changing a hospital's database is a deliberate step taken after a backup, not a side effect of a restart | `lifespan`, `schema_problem()` |
| Tests | The seeds, and so the tests, run the real migrations | The tests check the schema that is actually deployed; it costs about 1 second | `pcm/seed.py`, `tests/test_migrations.py` |
| Timezone-aware timestamps | Separate follow-up, not part of the baseline | Changes the deadline maths and display; it will be the first real migration | — |
| Constraint names | A fixed naming convention on `Base.metadata` | Migrations can find and change constraints on SQLite and PostgreSQL | `NAMING_CONVENTION` |

## CI (decided 23 Dec 2026)

Confirmed by the founder as recommended.

| Decision | Chosen | Why | Where |
|---|---|---|---|
| Type checking | mypy blocks merges; all existing errors were fixed first | Type errors in the scoring and permission code are bugs waiting to happen | `[tool.mypy]`, CI `types` job |
| Python versions tested | 3.11 (the minimum in `pyproject.toml`) and 3.13 (the version in use) | Catches use of features newer than the declared minimum | CI `test` matrix |
| Dependency updates | Dependabot, monthly, grouped; never auto-merged | Security fixes in pinned versions are not missed, without a stream of PRs | `.github/dependabot.yml` |
| Long lines | Not checked (`E501` off) | The code base uses long lines on purpose; turning on `ruff format` would rewrite most files and is a separate decision | `[tool.ruff.lint]` |
| Coverage floor | 80% (88% today) | Stops coverage sliding without blocking small changes | `[tool.coverage.report]` |
| Requiring CI before merge | Not set: branch protection is a repository setting only the owner can change | — | GitHub Settings → Branches |

## KPI catalogue (pcm/catalogue.py)

| Item | Status |
|---|---|
| Demo network is fictional ("Nirvaha Health Network", 49 hospitals, ~14,850 beds); no real hospital or site names, so invented scores are never attached to real places | Chosen |
| 49 departments; all 32 NABH 6th-edition organisational KPIs and 18 speciality KPIs mapped to departments, plus guideline (Core) and hospital-set KPIs | Chosen |
| NABH KPI list taken from secondary summaries; verify wording and formulas against the official NABH 6th-edition guidebook before a pilot | Open |
| All targets and floors are illustrative; each hospital's HOD and quality head propose, director approves | Open (set in pilot) |
