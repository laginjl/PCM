# Security and privacy

Status: controls below are Implemented where stated. No outside security test or legal review has taken place. **Do not enter real hospital or patient data.** No statutory compliance is claimed.

## Implemented

* Second step at sign in: a six digit code from an authenticator app, with eight spare codes. Required for every role except staff, who may choose it. The key is encrypted with `PG_SECRET_KEY`.
* PostgreSQL shows and accepts only the rows of one hospital group in each transaction. The program connects as a user that owns nothing, and refuses to start if that user could bypass the rule.
* Notes that seem to hold a phone, Aadhaar, PAN or ABHA number or an email address are stopped with a warning. It cannot find names.
* Uploads: one file, 2 MB, .xlsx or .csv only, read and never kept or opened as a page.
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
* Loss of the newest events is seen only by comparing with a copy of the last seal kept elsewhere. `python -m precisiongate.ops seal` prints it and `ops check FILE` compares. The hospital must schedule it and store it elsewhere.
* A database owner can remove triggers. The seal then shows the damage.

## Reports without a name

The event stores no user, but a sign in record for that time exists. This is confidential, not anonymous, and staff must be told.

## Security release gate

Status: Proposed. No real hospital data until every line is done and signed by a named person. None is signed.

1. Second step at sign in: Implemented and Tested
2. Encryption in transit and at rest with managed keys: open, depends on the hospital's server
3. Row level separation of customers in the database: Implemented and Tested
4. Newest audit seal copied outside the system: command Implemented, daily schedule belongs to the installation
5. Recovery drill at real size
6. Outside security test, faults fixed
7. Retention, sharing and deletion rules
8. Legal review of controller and processor duties
9. Incident response plan: draft below, to be approved

## Before real data

Single sign on, encryption in transit and at rest with managed keys, retention and deletion rules, alerts, approved incident plan, ASVS 5.0.0 review, penetration test, legal review of controller and processor duties, and a data protection notice.

## Incident response plan

Status: Draft. Names, legal duties and time limits must be set by JLF StratX, the hospital and a lawyer.

1. **Notice.** Anyone who suspects a loss, a leak or a wrong result tells the named contact at once.
2. **Contain.** End the affected sessions and access. Disconnect the program if needed. Do not delete anything.
3. **Preserve.** Copy the database, the server log and the newest kept seal. Run `ops check` against that seal.
4. **Decide.** The hospital and JLF StratX record what happened, which data and whom it concerns.
5. **Inform.** The lawyer decides which authorities and people must be told, and by when.
6. **Repair.** Fix the cause, restore from backup if needed, change keys and passwords.
7. **Learn.** Write a review without blame within seven days and add a test for the cause.

## AI

No AI component exists and no data is sent to any AI provider.
