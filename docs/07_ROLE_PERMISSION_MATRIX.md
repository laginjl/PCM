# Role and permission matrix

Status: Implemented and Tested. Written from `precisiongate/services/access.py` by `tools/pg_docs.py`. Do not edit by hand.

Source: Charter Articles 23 and 24. A role counts only for its unit and the units below it, and only between its start and end dates.

| Power | Roles |
|---|---|
| See gates, grades and bands | Group chief executive, Group quality lead, Group clinical and quality council, Interim standards board, Hospital director, Quality head, Head of department, Auditor, read only |
| Compare hospitals in the League view | Group chief executive, Group quality lead, Group clinical and quality council, Interim standards board, Auditor, read only |
| Enter evidence for assigned indicators | Staff |
| Verify evidence as the named reviewer | Quality head |
| Report an incident | Group chief executive, Group quality lead, Group clinical and quality council, Interim standards board, Hospital director, Quality head, Head of department, Staff |
| Record containment of a critical event | Hospital director, Quality head, Head of department |
| Record the review of a critical event | Hospital director, Quality head |
| Sign the judgement of a unit they own | Group chief executive, Hospital director, Head of department |
| Decide a recorded disagreement one level up | Group chief executive, Hospital director |
| Propose local weights, targets, floors and not applicable status | Quality head, Head of department |
| Approve or refuse local weights, targets, floors and not applicable status | Hospital director |
| Propose a department's roll up adjustment | Hospital director |
| Approve or refuse a department's adjustment | Group quality lead |
| Propose a hospital's roll up adjustment | Group chief executive |
| Approve or refuse a hospital's adjustment | Interim standards board |
| Propose a Critical Requirement | Group quality lead |
| Ratify Critical Requirements | Group clinical and quality council |
| Move an improvement action through CARE | Hospital director, Quality head, Head of department |
| Set an attention item aside with a reason | Group chief executive, Hospital director, Head of department |
| Give and end access inside a hospital | Hospital director |
| Give and end access at group level and to hospital directors | Group chief executive |
| Read the audit trail | Group chief executive, Group quality lead, Hospital director, Auditor, read only |

Extra rules held by the service that owns the record:

* Nobody decides their own proposal or verifies their own entry.
* Only the named owner of a unit signs its judgement.
* Only the named person enters or verifies a KPI.
* Nobody changes their own access.
* The system administrator holds no governance power.
