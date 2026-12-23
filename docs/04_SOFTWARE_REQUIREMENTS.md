# Software requirements

The binding functional list is `02_PCM_CHARTER_TRACEABILITY.md`. This file holds the requirements that are not in the Charter.

| Id | Requirement | Status |
|---|---|---|
| NF 01 | The same inputs and frame always give the same score | Tested |
| NF 02 | Any stored score can be rebuilt from its stored inputs | Tested |
| NF 03 | One request is one transaction. A failure leaves nothing half done. | Implemented |
| NF 04 | Records of one customer are never visible to another | Tested |
| NF 05 | Every power is checked on the server | Tested |
| NF 06 | Usable at 1366 by 768 and above | Implemented, checked by eye |
| NF 07 | WCAG 2.2 AA | Automated check passed on 19 screens. Assistive technology test pending. |
| NF 08 | Works by keyboard | Implemented with standard links, buttons and forms. Not yet tested by a person who relies on it. |
| NF 09 | Page time under one second for 95 of 100 views with 20 people clicking without pause | Met in one test, see `13_TESTING_AND_QA.md` |
| NF 10 | Demo sign in without a password exists only in demo mode | Tested |
| NF 11 | Recovery time and data loss targets | Pending, to agree with the pilot hospital |
