# Decision log

Earlier founder decisions are in `DECISIONS.md`. Where they differ from PCM Version 2, Version 2 wins.

| Id | Date | Decision | Reason | Status |
|---|---|---|---|---|
| D 01 | 2026-12-22 | New package beside the old one | The old model cannot hold the evidence chain | Proposed |
| D 02 | 2026-12-22 | Modular monolith | One hospital must be able to run it | Proposed |
| D 03 | 2026-12-22 | Python, Starlette, PostgreSQL | Existing code, statistics, few parts | Proposed |
| D 04 | 2026-12-22 | Pages made on the server | Speed on old desktops, small attack surface | Proposed |
| D 05 | 2026-12-22 | Evidence and results are added, never rewritten | Articles 9, 25 and 26 | Implemented |
| D 06 | 2026-12-22 | Audit sealed with a key outside the database | Administrators must not alter outcomes silently | Implemented |
| D 07 | 2026-12-22 | A department head cannot change weights alone | Articles 23 and 24 | Pending the Product Owner |
| D 08 | 2026-12-22 | No AI in stage 1 | Rules and audit must be stable first | Implemented |
| D 09 | 2026-12-22 | Last seen time of a session is written at most once a minute | A write on every page made readers queue | Tested |
