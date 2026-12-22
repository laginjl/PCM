# Testing and quality

## Results on 22 December 2026

| Suite | Checks | Result |
|---|---|---|
| Engine, including generated property tests | 24 | Pass |
| Services | 33 | Pass |
| Web, permissions and a whole day end to end | 18 | Pass |
| PostgreSQL: migrations, locked records, 8 writers at once, backup and restore | 7 | Pass |
| Legacy product | 20 | Pass |

Also checked: all 758 stored demo scores rebuilt identically, and links crawled for 10 roles.

## Speed

One machine with 4 processor cores shared by the database, 4 web workers and the test itself, on PostgreSQL with 22 units and 17 cycles.

| Measure | Result |
|---|---|
| Typical page, one person | 13 to 69 ms |
| 20 people clicking without pause | half of pages within 0.2 s, 95 of 100 within 0.52 s |

This is one small test, not a capacity claim. Larger groups, imports and long running load are not measured.

## Accessibility

axe core 4.14.1 with WCAG 2.0 to 2.2 A and AA rules on 19 screens: no faults found. Automated rules find only part of the possible problems.

## Not done

Test with assistive technology, outside security test, recovery drill at real size, network failure tests, test in real hospital browsers.

## Run

```
pip install -r requirements.txt
pytest
PG_TEST_POSTGRES=postgresql+psycopg://user@host/empty_database pytest tests_pg/test_postgres.py
```
