# Deployment and operations

Status: local running is Tested. Production deployment is Proposed. Nothing is deployed for a hospital.

## Run the demo

```
PG_ENV=demo PG_DATABASE_URL=sqlite:////tmp/pg.db python -m precisiongate.seed
PG_ENV=demo PG_DATABASE_URL=sqlite:////tmp/pg.db uvicorn --factory precisiongate.web.app:create_app
```

## Settings

| Name | Use |
|---|---|
| `PG_DATABASE_URL` | Database address. PostgreSQL outside demo and tests. |
| `PG_AUDIT_KEY` | 32 characters or more, kept outside the database. Required outside demo. |
| `PG_ENV` | `demo` opens sign in without a password. Never set it with real data. |
| `PG_FIXED_NOW` | Fixed clock, honoured only in demo and test |

## Database

`alembic -c alembic_pg.ini upgrade head`

## Browser demo

`tools/browser_demo/build.py` packs the same application to run inside a web page, with no server. It is for showing, not for use. Serve the output folder with any web server, for example `python -m http.server`. It cannot run by opening the file directly.

The page retries a broken download twice, offers a way out when an answer takes over 25 seconds, notices when the program inside has stopped, and follows the browser's own Back and Forward.

## To settle with the pilot hospital

Cloud or own server, recovery time, backup schedule and test, monitoring, who holds the audit key, support hours, exit and return of data.
