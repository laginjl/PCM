# API and integration specification

Status: the intake service is Implemented and Tested. Everything else is Proposed. No live connection exists.

## Implemented

`services/evidence.py` `ingest` takes one figure for one KPI and cycle with its source system and reference, stores it as trust tier 1, ignores a repeat of the same content, and never replaces a figure entered by a person.

## Planned order

1. Excel and CSV templates with preview, rejected rows and import history
2. HTTPS JSON interface with a key for each source, repeat protection and a queue of failures
3. HL7 v2 and FHIR R4 with ABDM profiles, only where the hospital already uses them

## Rules for every source

* A source is named and approved before its first record.
* Mapping of codes is versioned and reviewed.
* Only totals and a case reference are taken, never names or contact details.
* Freshness is shown, and a silent source raises an alert.
* An import can be withdrawn by adding a correcting record, never by deletion.
