# Technical architecture

Status: Implemented for stage 1.

A modular monolith in Python: Starlette, SQLAlchemy 2, Jinja pages with a small script, Alembic, PostgreSQL. SQLite is for tests and the browser demo only.

| Layer | Folder | Rule |
|---|---|---|
| Domain | `precisiongate/domain` | Pure calculation. No database, web or AI. |
| Services | `precisiongate/services` | Workflows and authority. The only writers of records. |
| Records | `precisiongate/models.py`, `migrations` | One tenant on each business record |
| Web | `precisiongate/web` | Shows stored results. Never calculates a score. |

## Flow of one change

Request, session, authority check, service rule, record, audit seal, then `services/cycle.py` computes, measures again and refreshes attention, all in one transaction.

## The legacy package

`pcm/` is the earlier product and is untouched. It predates PCM Version 2: its least pillar value is 0.01, it has no floor rule, its band is a rule of thumb, and one KPI row carries the whole chain. It holds no real data. Retire it when the new package covers its charts, morning brief and questions to departments.

## Known limits

* Computing a cycle happens inside the request. Large groups will need a background worker.
* PostgreSQL enforces the separation of customers only when the program connects as its own user (`deploy/app_role.sql`). It refuses to start otherwise, outside demo and tests.
* A typed JSON interface for integrations is planned (`11_API_AND_INTEGRATION_SPECIFICATION.md`).
