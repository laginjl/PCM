# Database dictionary

Status: Implemented. Written from `precisiongate/models.py` by `tools/pg_docs.py`. Do not edit by hand.

Rows of nine record tables can be added but not changed or removed on PostgreSQL (`migrations/versions/0002_append_only.py`).

## adjustments

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| unit_id | INTEGER | no | units.id |
| factor | FLOAT | no |  |
| reason_code | VARCHAR(40) | no |  |
| effective_cycle | VARCHAR(7) | no |  |
| change_id | INTEGER | yes | change_requests.id |

## attention_policies

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| version | VARCHAR(20) | no |  |
| status | VARCHAR(20) | no |  |
| rules | JSON | no |  |
| effective_cycle | VARCHAR(7) | no |  |

## audit_events

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| at | DATETIME | no |  |
| user_id | INTEGER | yes | users.id |
| action | VARCHAR(60) | no |  |
| subject | VARCHAR(60) | no |  |
| subject_id | INTEGER | yes |  |
| unit_id | INTEGER | yes | units.id |
| detail | JSON | no |  |
| previous | VARCHAR(64) | no |  |
| seal | VARCHAR(64) | no |  |

## care_actions

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| item_id | INTEGER | no | gi_items.id |
| unit_id | INTEGER | no | units.id |
| kpi_id | INTEGER | no | kpis.id |
| stage | VARCHAR(12) | no |  |
| action | TEXT | no |  |
| expected_effect | TEXT | no |  |
| owner_id | INTEGER | yes | users.id |
| deadline | DATE | yes |  |
| executed_period | VARCHAR(7) | yes |  |
| loops | INTEGER | no |  |
| escalated | BOOLEAN | no |  |
| closed_at | DATETIME | yes |  |

## care_steps

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| care_id | INTEGER | no | care_actions.id |
| at | DATETIME | no |  |
| by_id | INTEGER | yes | users.id |
| stage | VARCHAR(12) | no |  |
| note | TEXT | no |  |
| detail | JSON | no |  |

## change_requests

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| kind | VARCHAR(30) | no |  |
| unit_id | INTEGER | no | units.id |
| kpi_id | INTEGER | yes | kpis.id |
| old | JSON | no |  |
| new | JSON | no |  |
| reason | TEXT | no |  |
| proposed_by_id | INTEGER | no | users.id |
| proposed_at | DATETIME | no |  |
| status | VARCHAR(12) | no |  |
| decided_by_id | INTEGER | yes | users.id |
| decided_at | DATETIME | yes |  |
| decision_note | TEXT | no |  |
| effective_cycle | VARCHAR(7) | yes |  |

## constructs

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| spec_id | INTEGER | no | metric_specs.id |
| kpi_id | INTEGER | no | kpis.id |
| evidence_id | INTEGER | no | evidence.id |
| period | VARCHAR(7) | no |  |
| value | FLOAT | no |  |
| n | FLOAT | no |  |
| low | FLOAT | no |  |
| high | FLOAT | no |  |
| interval_method | VARCHAR(40) | no |  |

## critical_events

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| unit_id | INTEGER | no | units.id |
| title | VARCHAR(200) | no |  |
| description | TEXT | no |  |
| critical | BOOLEAN | no |  |
| occurred_at | DATETIME | no |  |
| reported_at | DATETIME | no |  |
| reported_by_id | INTEGER | yes | users.id |
| contained_at | DATETIME | yes |  |
| contained_note | TEXT | no |  |
| contained_by_id | INTEGER | yes | users.id |
| reviewed_at | DATETIME | yes |  |
| review_note | TEXT | no |  |
| reviewed_by_id | INTEGER | yes | users.id |

## critical_requirements

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| code | VARCHAR(20) | no |  |
| kind | VARCHAR(20) | no |  |
| statement | TEXT | no |  |
| status | VARCHAR(12) | no |  |
| ratified_by_id | INTEGER | yes | users.id |
| effective_cycle | VARCHAR(7) | yes |  |
| spec_code | VARCHAR(20) | yes |  |
| hard_limit | FLOAT | yes |  |

## data_elements

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| evidence_id | INTEGER | no | evidence.id |
| variable | VARCHAR(40) | no |  |
| position | INTEGER | no |  |
| value | FLOAT | no |  |

## evaluations

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| kpi_id | INTEGER | no | kpis.id |
| period | VARCHAR(7) | no |  |
| view | VARCHAR(12) | no |  |
| standard_id | INTEGER | no | standards.id |
| construct_id | INTEGER | yes | constructs.id |
| applicability | VARCHAR(20) | no |  |
| trust_tier | INTEGER | yes |  |
| attainment | FLOAT | yes |  |
| low | FLOAT | yes |  |
| high | FLOAT | yes |  |
| too_few | BOOLEAN | no |  |

## evidence

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| observation_id | INTEGER | no | observations.id |
| kpi_id | INTEGER | no | kpis.id |
| period | VARCHAR(7) | no |  |
| content | JSON | no |  |
| source_system | VARCHAR(120) | no |  |
| source_reference | VARCHAR(160) | no |  |
| recorded_by_id | INTEGER | yes | users.id |
| recorded_at | DATETIME | no |  |
| content_hash | VARCHAR(64) | no |  |
| supersedes_id | INTEGER | yes | evidence.id |
| correction_reason | TEXT | yes |  |
| seconds | INTEGER | yes |  |
| import_id | INTEGER | yes | imports.id |

## frames

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| version | VARCHAR(40) | no |  |
| status | VARCHAR(20) | no |  |
| constants | JSON | no |  |
| fingerprint | VARCHAR(64) | no |  |
| effective_cycle | VARCHAR(7) | no |  |
| reason | TEXT | no |  |
| approved_by_id | INTEGER | yes | users.id |

## gi_items

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| key | VARCHAR(80) | no |  |
| period | VARCHAR(7) | no |  |
| unit_id | INTEGER | no | units.id |
| kpi_id | INTEGER | yes | kpis.id |
| event_id | INTEGER | yes | critical_events.id |
| basis | VARCHAR(10) | no |  |
| pillar | VARCHAR(20) | yes |  |
| headline | VARCHAR(240) | no |  |
| detail | JSON | no |  |
| decision_required | TEXT | no |  |
| priority | INTEGER | no |  |
| owner_id | INTEGER | yes | users.id |
| deadline | DATE | no |  |
| policy_id | INTEGER | no | attention_policies.id |
| created_at | DATETIME | no |  |
| status | VARCHAR(12) | no |  |
| status_note | TEXT | no |  |

## imports

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| user_id | INTEGER | no | users.id |
| period | VARCHAR(7) | no |  |
| file_name | VARCHAR(160) | no |  |
| file_hash | VARCHAR(64) | no |  |
| read_at | DATETIME | no |  |
| confirmed_at | DATETIME | yes |  |
| rows | JSON | no |  |

## indicators

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| spec_id | INTEGER | no | metric_specs.id |
| pillar | VARCHAR(20) | no |  |
| template | VARCHAR(40) | no |  |
| relevance | TEXT | no |  |
| core | BOOLEAN | no |  |
| held_out | BOOLEAN | no |  |

## judgements

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| unit_id | INTEGER | no | units.id |
| period | VARCHAR(7) | no |  |
| revision | INTEGER | no |  |
| current | BOOLEAN | no |  |
| frame_id | INTEGER | no | frames.id |
| computed_at | DATETIME | no |  |
| inputs_hash | VARCHAR(64) | no |  |
| gate | VARCHAR(10) | no |  |
| breaches | INTEGER | no |  |
| open_events | INTEGER | no |  |
| signed_by_id | INTEGER | yes | users.id |
| signed_at | DATETIME | yes |  |
| explanation | TEXT | no |  |
| disagrees | BOOLEAN | no |  |
| disagreement_decision | TEXT | no |  |
| disagreement_decided_by_id | INTEGER | yes | users.id |

## kpis

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| indicator_id | INTEGER | no | indicators.id |
| unit_id | INTEGER | no | units.id |
| weight | FLOAT | no |  |
| due_day | INTEGER | no |  |
| automatic | BOOLEAN | no |  |
| enterer_id | INTEGER | yes | users.id |
| owner_id | INTEGER | no | users.id |
| reviewer_id | INTEGER | no | users.id |
| approver_id | INTEGER | no | users.id |

## licences

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| unit_id | INTEGER | no | units.id |
| name | VARCHAR(160) | no |  |
| authority | VARCHAR(160) | no |  |
| valid_to | DATE | no |  |
| reference | VARCHAR(200) | no |  |
| replaces_id | INTEGER | yes | licences.id |
| recorded_at | DATETIME | yes |  |
| change_id | INTEGER | yes | change_requests.id |

## login_sessions

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| token_hash | VARCHAR(64) | no |  |
| user_id | INTEGER | no | users.id |
| created_at | DATETIME | no |  |
| last_seen_at | DATETIME | no |  |
| ended_at | DATETIME | yes |  |
| halfway | BOOLEAN | no |  |

## metric_specs

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| code | VARCHAR(20) | no |  |
| version | INTEGER | no |  |
| name | VARCHAR(200) | no |  |
| definition | TEXT | no |  |
| kind | VARCHAR(20) | no |  |
| numerator | TEXT | no |  |
| denominator | TEXT | no |  |
| multiplier | FLOAT | no |  |
| unit_label | VARCHAR(40) | no |  |
| higher_is_better | BOOLEAN | no |  |
| source_system | VARCHAR(120) | no |  |
| frequency | VARCHAR(20) | no |  |
| minimum_volume | FLOAT | no |  |
| risk_adjustment | TEXT | no |  |
| spc_method | VARCHAR(10) | no |  |
| reference | VARCHAR(200) | no |  |
| status | VARCHAR(20) | no |  |
| effective_cycle | VARCHAR(7) | no |  |

## not_applicable

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| kpi_id | INTEGER | no | kpis.id |
| reason | TEXT | no |  |
| from_cycle | VARCHAR(7) | no |  |
| expires_cycle | VARCHAR(7) | no |  |
| change_id | INTEGER | no | change_requests.id |

## observations

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| unit_id | INTEGER | no | units.id |
| period | VARCHAR(7) | no |  |
| observed_at | DATETIME | no |  |
| what | TEXT | no |  |
| case_ref | VARCHAR(40) | yes |  |

## performance_states

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| evaluation_id | INTEGER | no | evaluations.id |
| state | VARCHAR(20) | no |  |

## role_assignments

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| user_id | INTEGER | no | users.id |
| role | VARCHAR(30) | no |  |
| unit_id | INTEGER | no | units.id |
| starts | DATETIME | no |  |
| ends | DATETIME | yes |  |
| granted_by_id | INTEGER | yes | users.id |

## scores

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| judgement_id | INTEGER | no | judgements.id |
| view | VARCHAR(12) | no |  |
| grade | FLOAT | yes |  |
| uncapped | FLOAT | yes |  |
| capped_by | JSON | no |  |
| band_low | FLOAT | no |  |
| band_high | FLOAT | no |  |
| pillars | JSON | no |  |
| pillars_low | JSON | no |  |
| pillars_high | JSON | no |  |
| not_applicable | JSON | no |  |
| weights | JSON | no |  |
| due | INTEGER | no |  |
| received | INTEGER | no |  |
| capped_below | INTEGER | no |  |
| unadjusted_grade | FLOAT | yes |  |
| inputs | JSON | no |  |

## standards

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| indicator_id | INTEGER | no | indicators.id |
| unit_id | INTEGER | yes | units.id |
| floor | FLOAT | no |  |
| target | FLOAT | no |  |
| source | VARCHAR(200) | no |  |
| version | INTEGER | no |  |
| effective_cycle | VARCHAR(7) | no |  |
| review_by | DATE | yes |  |
| change_id | INTEGER | yes | change_requests.id |

## tenants

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| name | VARCHAR(160) | no |  |
| synthetic | BOOLEAN | no |  |

## unit_activity

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| unit_id | INTEGER | no | units.id |
| activity | FLOAT | no |  |
| effective_cycle | VARCHAR(7) | no |  |
| change_id | INTEGER | yes | change_requests.id |

## units

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| parent_id | INTEGER | yes | units.id |
| level | VARCHAR(20) | no |  |
| name | VARCHAR(160) | no |  |
| unit_type | VARCHAR(30) | no |  |
| template | VARCHAR(40) | no |  |
| owner_id | INTEGER | yes | users.id |
| activity | FLOAT | no |  |
| activity_basis | VARCHAR(80) | no |  |
| effective_from | DATE | no |  |
| effective_to | DATE | yes |  |

## users

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| login | VARCHAR(120) | no |  |
| name | VARCHAR(120) | no |  |
| title | VARCHAR(120) | no |  |
| password_hash | VARCHAR(200) | yes |  |
| active | BOOLEAN | no |  |
| failed_logins | INTEGER | no |  |
| locked_until | DATETIME | yes |  |
| must_change | BOOLEAN | no |  |
| second_key | VARCHAR(255) | yes |  |
| second_step | BOOLEAN | no |  |
| second_last | INTEGER | yes |  |
| recovery | JSON | yes |  |

## validations

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| evidence_id | INTEGER | no | evidence.id |
| complete | BOOLEAN | no |  |
| plausible | BOOLEAN | no |  |
| source_checked | BOOLEAN | no |  |
| accepted | BOOLEAN | no |  |
| trust_tier | INTEGER | no |  |
| note | TEXT | no |  |
| validated_by_id | INTEGER | yes | users.id |
| validated_at | DATETIME | no |  |

## weight_sets

| Field | Type | Empty allowed | Points to |
|---|---|---|---|
| id | INTEGER | no |  |
| tenant_id | INTEGER | no | tenants.id |
| template | VARCHAR(40) | yes |  |
| unit_type | VARCHAR(30) | yes |  |
| unit_id | INTEGER | yes | units.id |
| weights | JSON | no |  |
| not_applicable | JSON | no |  |
| version | INTEGER | no |  |
| effective_cycle | VARCHAR(7) | no |  |
| change_id | INTEGER | yes | change_requests.id |
