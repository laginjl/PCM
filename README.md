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

## Who sees what (founder rules, 14 Dec 2026)

| Role | Sees | Can change |
|---|---|---|
| Group CEO | Every hospital | Gives senior leadership access to any hospitals; lets one hospital's director see another hospital; sets each hospital's weight in the group score. Cannot give access to people inside a hospital. |
| Senior leadership (COO, CFO…) | Only what the CEO grants | — |
| Hospital director | Their whole hospital | Sole authority inside it: gives or blocks access for anyone there (ops manager, finance manager…), sets department weights, approves HOD requests, can let an HOD change KPI weights directly. Cannot change the hospital's weight set by the CEO. |
| Hospital manager (ops, finance…) | Only what the director grants | — |
| HOD | Their own department, with a department view of every KPI's importance and performance and who on the team does what | Sets up KPIs; weight changes go to the director as requests and apply automatically on approval. |
| Staff | No scores, no graphs | Enter their own KPIs, report incidents, answer questions. |

Anyone who can see a unit can ask a named person there a question. It pops up on that person's screen until answered. Incident reporting is open to everyone. The scoring formula cannot be edited in the app by anyone. Access grants are never deleted, only revoked, and every change is in the audit log.

## The AI coordinator

A coordinator panel (✦) on every screen lists what needs you, drafts questions and reminders, explains why a KPI moved, and lists points to weigh before a director approves a request. It suggests only: it cannot change scores, weights, approvals, safety gates or access. It runs **simulated** (template wording) unless a model such as MedGemma is connected on the hospital's own server. See [docs/AI_COORDINATOR.md](docs/AI_COORDINATOR.md).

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

Roles: staff (KPI owner), reviewer, HOD, quality head, hospital manager, hospital director, senior leadership, group CEO, auditor.

## Run it

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m pcm.seed                 # loads the synthetic demo group into pcm.db (3 hospitals)
python -m pcm.seed --hospitals 120 # or a large chain, to see the command view at scale
python -m pcm.seed_network         # or the realistic 49-hospital "Nirvaha Health Network" (6 months of data) with the full department and NABH KPI catalogue
uvicorn pcm.app:app --reload       # open http://127.0.0.1:8000 and pick a demo user
pytest                             # 33 tests
python -m pcm.export_demo demo     # optional: static, clickable copy of the command view
```

Settings: `PCM_DATABASE_URL` (default `sqlite:///./pcm.db`; any SQLAlchemy URL works) and `PCM_SECRET` (session key, which must be set in any real deployment).

Demo scenario worth opening:
- Sign in as the **Group CEO**. Lakeview is ranked first because a critical-event review is overdue.
- Sign in as the **Northside Director** and open ER-01 door-to-balloon. Case MI-2301 was entered as 180, then corrected to 280, and no incident report was filed. Both values and the reason are on record.

## Not in the MVP (deliberately)

The MVP leaves out:
- Real sign-in (SSO or OTP); the demo uses a user picker.
- HIS integration.
- Multi-tenant hosting.
- Notifications (WhatsApp or e-mail).
- A real AI model (the coordinator runs simulated until MedGemma is hosted; see docs/AI_COORDINATOR.md).

These come in later phases of the blueprint. Sign-in and hosting must be in place before any real hospital data is entered.

## Ownership

Copyright © 2026 JLF StratX Private Limited. All rights reserved. This is pending legal advice on assigning the v1 documents (see decision 9). No licence is granted to use, copy or modify this code.
