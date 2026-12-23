# API and integration specification

Status: the intake service and the Excel and CSV import are Implemented and Tested. Everything else is Proposed. No live connection exists.

## Implemented

`services/evidence.py` `ingest` takes one figure for one KPI and cycle with its source system and reference, stores it as trust tier 1, ignores a repeat of the same content, and never replaces a figure entered by a person.

`services/importing.py` brings in an .xlsx or .csv file of up to 2 MB:

1. The person downloads a sheet that holds only their own indicators, with what is already recorded filled in.
2. The file is read and every row is shown as ready, to be corrected, already recorded or empty. Nothing is saved yet.
3. The person confirms. Only ready rows are saved, as tier 3 until the quality head checks them.

A file never gives a person more power than the entry form: the same rules on indicator, month and person apply.

## Planned order

1. Excel and CSV (done)
2. HTTPS JSON interface with a key for each source, repeat protection and a queue of failures
3. HL7 v2 and FHIR R4 with ABDM profiles, only where the hospital already uses them

## Rules for every source

* A source is named and approved before its first record.
* Mapping of codes is versioned and reviewed.
* Only totals and a case reference are taken, never names or contact details.
* Freshness is shown, and a silent source raises an alert.
* An import can be withdrawn by adding a correcting record, never by deletion.
