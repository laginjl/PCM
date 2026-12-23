# Deployment and operations

Status: local running is Tested. Production deployment is Proposed. Nothing is deployed for a hospital.

## Run the demo

```
PG_ENV=demo PG_DATABASE_URL=sqlite:////tmp/pg.db python -m precisiongate.seed
PG_ENV=demo PG_DATABASE_URL=sqlite:////tmp/pg.db uvicorn --factory precisiongate.web.app:create_app
```

## Install

Tried on one machine with Docker: built, prepared, started and signed in. Not tried in a hospital.

```
cp deploy/settings.example deploy/settings      # fill in the four secrets
docker compose --env-file deploy/settings -f deploy/compose.yaml up -d --build
docker compose --env-file deploy/settings -f deploy/compose.yaml exec program python -m precisiongate.ops ready
```

The program listens on this machine only. Put a web server with a certificate in front of it.

## Start a hospital group

`ops start GROUP LOGIN NAME` begins an empty group and prints the first password of its chief executive. `ops appoint GROUP ROLE LOGIN NAME` names a standards board member or a system administrator. Everything else is set up on screen. The scoring rules arrive marked provisional, the Critical Requirements arrive as candidates, and no indicator or target is invented.

## Every day

* `ops seal` into a file kept on another system
* `pg_dump` of the database, kept on another system. The two keys must never be in the same place as the backup

## Every month

* Restore the newest backup on a test machine and run `ops check` with the kept seal

## Settings

| Name | Use |
|---|---|
| `PG_DATABASE_URL` | Database address. PostgreSQL outside demo and tests. |
| `PG_AUDIT_KEY` | 32 characters or more, kept outside the database. Required outside demo. |
| `PG_SECRET_KEY` | 32 characters or more, encrypts the second step. If it is lost, every person must set up the second step again |
| `PG_ENV` | `demo` opens sign in without a password. Never set it with real data. |
| `PG_FIXED_NOW` | Fixed clock, honoured only in demo and test |

## Database

`alembic -c alembic_pg.ini upgrade head`

## Browser demo

`tools/browser_demo/build.py` packs the same application to run inside a web page, with no server. It is for showing, not for use. Serve the output folder with any web server, for example `python -m http.server`. It cannot run by opening the file directly.

The page retries a broken download twice, offers a way out when an answer takes over 25 seconds, notices when the program inside has stopped, and follows the browser's own Back and Forward.

## To settle with the pilot hospital

Cloud or own server, recovery time, backup schedule and test, monitoring, who holds the audit key, support hours, exit and return of data.
