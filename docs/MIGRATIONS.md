# Database migrations

PrecisionGate's schema is built and changed only by [Alembic](https://alembic.sqlalchemy.org/) migrations in `pcm/migrations/versions/`. The app never creates or alters tables. At startup it checks that the database is at the latest migration and refuses to start otherwise, with a message saying what to run (`pcm.db.schema_problem()`).

The database URL comes from `PCM_DATABASE_URL`, never from `alembic.ini`.

## Commands

Run these from the repository root.

| Task | Command |
|---|---|
| Bring a database up to date | `alembic upgrade head` |
| See where a database is | `alembic current` |
| Check the models and migrations agree | `alembic check` |
| Write a migration after changing `pcm/models.py` | `alembic revision --autogenerate -m "add phone to units"` |
| Undo the last migration | `alembic downgrade -1` |
| Print the SQL instead of running it (for a DBA to review) | `alembic upgrade head --sql` |
| Load demo data (drops everything, then migrates) | `python -m pcm.seed` |

## Rules

1. **One migration per schema change, in the same commit as the model change.** `tests/test_migrations.py` fails if the models and migrations disagree.
2. **Read every generated migration before committing.** Autogenerate misses some things, such as renames (it sees a drop and an add) and server defaults. Give the file a docstring saying what it does and why.
3. **Every migration has a working downgrade.** The tests run upgrade, downgrade and upgrade again.
4. **Never edit a migration that has been applied anywhere outside your machine.** Write a new one instead.
5. **Keep data changes separate from schema changes.** A data migration (backfilling or converting values) gets its own revision, and must be safe to run on a large table.
6. **Destructive changes take two steps, and approval.** To drop or rename a column or table:
   - first release: add the new column, copy the data, and switch the code to it;
   - later release, after approval and a backup: drop the old column.

   Never drop clinical or audit data in the same release that stops using it.
7. **Back up before upgrading any database that isn't a developer's own.** Upgrading is a deliberate deployment step. The app never does it on its own.
8. **Keep a single head.** If two branches both add a migration, merge them with `alembic merge` before release. A test enforces this.

## Testing on PostgreSQL

The migration tests always run on SQLite. To run them on PostgreSQL too, point `PCM_TEST_POSTGRES_URL` at an empty, throwaway UTF-8 database. **Every table in it is dropped.**

```bash
pip install "psycopg[binary]"
PCM_TEST_POSTGRES_URL="postgresql+psycopg://user@localhost/pcm_test" pytest tests/test_migrations.py
```

The PostgreSQL driver is not in `requirements.txt` until the hosting decision is made (`docs/DECISIONS.md` #7).

## History

| Revision | What |
|---|---|
| 0001 | Baseline: the ten tables as of 12 Dec 2026. No database was migrated into it; every earlier database held demo data only and is re-seeded. |
