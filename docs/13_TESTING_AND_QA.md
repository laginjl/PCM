# Testing and quality

## Results on 23 December 2026

| Suite | Checks | Result |
|---|---|---|
| Engine, including generated property tests | 24 | Pass |
| Services | 33 | Pass |
| Setup: authority, next cycle, licences, access | 26 | Pass |
| Web, permissions and a whole day end to end | 34 | Pass |
| Import, second step, personal data, report, audit sample, new group | 42 | Pass |
| PostgreSQL: migrations, locked records, separation of groups, 8 writers at once, backup and restore | 12 | Pass |
| Legacy product | 20 | Pass |

Also checked: all 379 demo judgements identical before and after the setup change, and every link opened as 12 people without an error.

## Speed

One machine with 4 processor cores shared by the database, 2 web workers and the test itself, on PostgreSQL with 22 units and 17 cycles.

| Measure | Result |
|---|---|
| Median page, one person | 14 to 51 ms by page. The setup progress page took about 250 ms once |
| 20 people clicking without pause | half of pages within 0.72 s, 95 of 100 within 1.05 s |

This is one small test, not a capacity claim. Stage 1 was measured with 4 workers, so the two runs cannot be compared.

## Interface

* 273 page views at 360, 390, 820, 1024, 1366, 1440 and 1920 pixels: nothing overflows.
* axe core with WCAG A and AA rules up to 2.2 on 42 page views of 5 roles: 2 faults found and fixed, none on the second run. Automated rules find only part of the possible problems.
* Keyboard only: sign in, skip link, report an incident, search and account menu work.

* After stage 2 part 2: axe core found nothing on 294 page views, and no link was broken for 12 people.
* Import, refused forms, report and second step tried in a real browser. The installation package was built and started once with Docker.

## Not done

Test with assistive technology, outside security test, recovery drill at real size, network failure tests, test in real hospital browsers.

## Run

```
pip install -r requirements.txt
pytest
PG_TEST_POSTGRES=postgresql+psycopg://user@host/empty_database pytest tests_pg/test_postgres.py
```
