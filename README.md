# PrecisionGate — pilot MVP

PrecisionGate is the software form of **PCM (Precision Care Management)**: a performance and governance layer that sits on top of NABH/JCI accreditation and makes every department's priorities explicit, measured and owned.

This repository holds the **Emergency Department pilot MVP** described in *PCM v2.0 — Unified Framework and PrecisionGate Blueprint (Proposal)*. It runs on **synthetic demo data only**: a fictional three-hospital group. Targets and floors are illustrative until a hospital ratifies them.

> Status: proposal-stage software. Scoring defaults await founder ratification. See [docs/DECISIONS.md](docs/DECISIONS.md).

## Scoring model: gate, grade and band (v2.0 proposal)

It replaces the three v1 formulas: Constitution S = 2K + A, the Map's dual pipeline, and the Overview's weighted mean.

- **Gate.** Critical (P1) events must be contained within 24 hours and reviewed within 7 days. A unit is in *breach* only when a deadline is overdue. Every event is still counted and shown. Breaches roll up, so a breach anywhere is visible at group level, but they never zero the grade.
- **Grade.** A weighted **geometric** mean of five pillar values: Safety & Governance, Clinical Quality Outcomes, Operational Efficiency, Patient & Staff Experience, and Financial Stability. A weak pillar cannot be hidden by strong ones, and safety has a minimum weight (30% in critical care, 20% elsewhere). Not-applicable pillars drop out, and the remaining weights are renormalised. Missing data is never scored as zero; it lowers completeness.
- **Band.** Each grade is shown as a range that widens with missing, low-trust or low-volume data. Below 80% completeness the grade is marked unreliable.
- **Roll-up.** A parent is scored per pillar from its children (weighted by λ), then with the parent's own weights. It is not an average of child grades.
- **Ranking.** Worst first, by gate status, then distance below each unit's own targets. Grades built on different weights are not compared directly.

The pure engine is in `pcm/scoring.py`, and `tests/test_scoring.py` reproduces the v2.0 worked example.

## The command view

The first screen for the group CEO, hospital directors and HODs. It shows one big score for your scope, the safety gate, the five pillars, and a short "needs attention today" list. Below that are all your hospitals at once, as a dot strip and colour-coded tiles, with search, region filters and sort options. Click a hospital, then a department, then a KPI to drill down. Each level animates in. It is built to stay fast for chains of 150 or more hospitals. See [docs/DESIGN.md](docs/DESIGN.md) for the research behind it.

## What the MVP does

| Area | Feature |
|------|---------|
| Data entry | Keyboard-first entry grid for KPI owners (nurses, coordinators), with live red warnings at the floor. Each entry is stamped with who entered it and when, and late entries are flagged. |
| Data integrity | Entries are append-only. A correction creates a new version with a reason, so the original value is never overwritten. Every action goes to an audit log, exportable as CSV. No patient identifiers are stored, only the hospital's case number. |
| Drill-down | Group → hospital → department → KPI → individual entry and its history. |
| Critical events | P1–P4 incident reports linked to entries and KPIs, with containment and review steps against the deadlines. |
| Governance | The HOD or quality head proposes target, floor, weight or not-applicable changes. Only the director or group CEO approves, and never their own proposal. Weights that break the safety floor are refused. |
| Follow-up | Flags (questions to a department) and CARE actions: calibrate → analyse → refine → execute → closed. |
| Source check | A reviewer samples entries against the source register. |
| Morning brief | A rules-based, ranked list per role: breaches, deadlines due soon, KPIs at the floor with no incident report, unanswered flags, and missing data. |

Roles: KPI owner, reviewer, HOD, quality head, hospital director, group CEO, auditor.

## Permissions

Who may do what is decided in one place, `pcm/permissions.py`. Every write route checks it, and the templates read the same table, so a form is shown only to roles the server will accept it from. Each check has three parts: the role must be allowed; the unit must be the user's own or below it; and any rule about the specific record must hold.

| Action | Allowed |
|---|---|
| View pages, the command view and CSV exports | Every role, within their own unit and below |
| Enter or correct KPI values | KPI owner (only KPIs they own), reviewer, HOD |
| Report an incident | Every role except the auditor |
| Record containment or review of a critical event | HOD, quality head, hospital director (not the group CEO) |
| Raise a flag | Hospital director, group CEO, quality head |
| Answer a flag | The HOD of that department |
| Create a corrective action | HOD, quality head, hospital director. The action's owner must work in or above the unit |
| Advance a corrective action | The action's owner, or the HOD, quality head or hospital director |
| Propose a configuration change | HOD, quality head |
| Approve or refuse a change | Hospital director, group CEO; never their own proposal |
| Source check | Reviewer, HOD, quality head; never their own entry |
| Audit log | Hospital director, group CEO, quality head, auditor. Hospital-level users see only their hospital's events |

The auditor is read-only. Ids sent in forms (linked entries and KPIs, action owners) must belong to the unit, or the request is refused. Cross-site form posts are refused, and the session cookie is `SameSite=strict`.

The demo sign-in still lets anyone pick any user, so these rules protect real data only once real sign-in replaces it.

## Run it

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt  # runtime plus test and check tools (requirements.txt alone to only run the app)
python -m pcm.seed                 # builds pcm.db through the migrations and loads the synthetic demo group (3 hospitals)
python -m pcm.seed --hospitals 120 # or a large chain, to see the command view at scale
python -m pcm.seed_network         # or the realistic 49-hospital "Nirvaha Health Network" (6 months of data) with the full department and NABH KPI catalogue
PCM_ENV=dev uvicorn pcm.app:app --reload  # open http://127.0.0.1:8000 and pick a demo user
pytest
python -m pcm.export_demo demo     # optional: static, clickable copy of the command view
```

Settings:
- `PCM_DATABASE_URL`: default `sqlite:///./pcm.db`; any SQLAlchemy URL works.
- `PCM_SECRET`: the session-signing key, at least 32 random characters. The app refuses to start without it unless `PCM_ENV=dev`.
- `PCM_ENV=dev`: local development only; allows a built-in session key.
- `PCM_HTTPS_ONLY=1`: send the session cookie over HTTPS only. Set it in any deployment served over HTTPS.
- `PCM_TRUSTED_HOSTS`: comma-separated extra `host[:port]` values that forms may be posted from, for example the public name when a reverse proxy rewrites the `Host` header.

The schema is managed by Alembic migrations, and the app refuses to start on a database that isn't at the latest one. To bring an existing database up to date, back it up and run `alembic upgrade head`. A `pcm.db` made before 12 Dec 2026 predates migrations: run `python -m pcm.seed` again. See [docs/MIGRATIONS.md](docs/MIGRATIONS.md).

## Checks and CI

Every push to any branch, and every pull request, runs [`.github/workflows/ci.yml`](.github/workflows/ci.yml). It has three jobs, and each must pass:

| Job | What it checks | Run it locally |
|---|---|---|
| Lint | `ruff` rules in `pyproject.toml` | `ruff check .` |
| Types | `mypy` on `pcm/` | `mypy` |
| Tests (Python 3.11 and 3.13) | All tests, coverage of at least 80%, and the migration tests on PostgreSQL 16 as well as SQLite | `pytest --cov` |

All settings live in `pyproject.toml`, so a local run checks exactly what CI checks. To include PostgreSQL locally, set `PCM_TEST_POSTGRES_URL` (see [docs/MIGRATIONS.md](docs/MIGRATIONS.md)).

Dependabot opens grouped update pull requests once a month for Python packages and GitHub Actions. They run through CI like any other change and are never merged automatically.

Demo scenario worth opening:
- Sign in as the **Group CEO**. Lakeview is ranked first because a critical-event review is overdue.
- Sign in as the **Northside Director** and open ER-01 door-to-balloon. Case MI-2301 was entered as 180, then corrected to 280, and no incident report was filed. Both values and the reason are on record.

## Not in the MVP (deliberately)

The MVP leaves out:
- Real sign-in (SSO or OTP); the demo uses a user picker.
- HIS integration.
- Multi-tenant hosting.
- Notifications (WhatsApp or e-mail).
- AI summaries.

These come in later phases of the blueprint. Sign-in and hosting must be in place before any real hospital data is entered.

## Ownership

Copyright © 2026 JLF StratX Private Limited. All rights reserved. This is pending legal advice on assigning the v1 documents (see decision 9). No licence is granted to use, copy or modify this code.
