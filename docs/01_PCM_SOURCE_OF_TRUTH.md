# PCM source of truth

Status: Approved source. The interpretations below are Proposed.

Controlling document: Precision Care Management, Version 2, December 2026 (`PCM_Lathis_Version2_SSRN.pdf`, 134 pages, held in the project files).

## Order of authority

1. Law and mandatory regulation
2. PCM Charter, Articles 1 to 35
3. Chapters of PCM Version 2
4. Approved companion documents
5. Approved product specifications
6. Technical decisions

A conflict is written down and raised. It is never settled silently in code.

## Interpretations made while building

| Id | Point | Reading used |
|---|---|---|
| AS 01 | An applicable pillar with no evidence at all | The grade is withheld and the band is shown. Its weight is not shared out, because it was never marked not applicable. |
| AS 02 | Completeness of a parent | Received divided by due, added up over its children |
| AS 03 | A KPI under its minimum volume | Not scored. It enters the band at 0 and at 1 and counts as received. |
| AS 04 | How long a breach lasts | Until the late step is done. The lateness stays in the record. |
| AS 05 | When the gate of a cycle is read | Up to the end of the month after the cycle, then fixed |
| AS 06 | League comparison of different kinds of hospital | The stored pillar profiles are compared under the group template as common weights |
| AS 07 | Reasonable alternative weights | Each pillar weight moved up and down by a quarter, the rest rescaled |
| AS 09 | Who changes structure, the Charter being silent | Department and activity: hospital director proposes, group quality lead approves. New hospital: group chief executive proposes, group quality lead approves. Approved by the Product Owner 2026-12-23 |
| AS 10 | Licence renewal | Quality head records, hospital director confirms, counts at once. The past stays as it was. Approved by the Product Owner 2026-12-23 |
| AS 11 | Group weights and standards | Group chief executive or group quality lead proposes, the other approves. Approved by the Product Owner 2026-12-23 |
| AS 12 | Core and local indicators | Core: group quality lead proposes, council ratifies. Local indicators never enter League view. Approved by the Product Owner 2026-12-23 |
| AS 08 | When an action returns to Analyze | After three measured periods without a confirming signal |

## Conflicts raised to the Product Owner

| Id | Conflict | Handling |
|---|---|---|
| CF 01 | A director letting a department head change weights alone conflicts with Articles 23 and 24 | The Charter is followed until amended |
| CF 02 | Activity in patient days, visits and procedures cannot be added as they stand (Article 20) | One declared activity unit for each parent, with a provisional conversion |
| CF 03 | A capped department may not show in its hospital's grade | Formula unchanged. The count of capped units below is displayed. |
