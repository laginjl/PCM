# Security and privacy

Status: controls below are Implemented where stated. No outside security test or legal review has taken place. **Do not enter real hospital or patient data.** No statutory compliance is claimed.

## Implemented

* Passwords hashed with scrypt. Lock for 15 minutes after 5 failures. Sign out after 30 idle minutes or 12 hours.
* Session tokens stored only as hashes, in a strict, script proof cookie.
* Posts from another site refused. Content policy blocks outside and inline scripts.
* Authority and customer scope checked on the server.
* Audit chain sealed with `PG_AUDIT_KEY`, which must be kept outside the database.
* Every value a person types is written as text. A test types code into six fields and opens the pages that repeat them, as five people.
* A crash shows a plain page with a reference. The detail goes to the server log only.
* No connection, lock or statement can wait without an end: 5, 10 and 30 seconds.
* PostgreSQL triggers refuse change or removal on nine record tables.

## What the seal does not cover

* A person holding both the database and the key could rewrite history.
* Loss of the newest events is seen only by comparing with a copy of the last seal kept elsewhere. That copy is not automated yet.
* A database owner can remove triggers. The seal then shows the damage.

## Reports without a name

The event stores no user, but a sign in record for that time exists. This is confidential, not anonymous, and staff must be told.

## Security release gate

Status: Proposed. No real hospital data until every line is done and signed by a named person. None is complete.

1. Second step at sign in
2. Encryption in transit and at rest with managed keys
3. Row level separation of customers in the database
4. Newest audit seal copied outside the system
5. Recovery drill at real size
6. Outside security test, faults fixed
7. Retention, sharing and deletion rules
8. Legal review of controller and processor duties
9. Incident response plan

## Before real data

Two factor sign in, single sign on, encryption in transit and at rest with managed keys, row level security, retention and deletion rules, a check for names typed into notes, alerts, incident plan, ASVS 5.0.0 review, penetration test, legal review of controller and processor duties, and a data protection notice.

## AI

No AI component exists and no data is sent to any AI provider.
