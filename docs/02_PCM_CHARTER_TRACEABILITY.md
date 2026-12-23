# PCM Charter traceability

Status: Implemented for the first stage, pending the Product Owner's review. Paths are inside `precisiongate/`, checks inside `tests_pg/`.

Tested means automated checks cover it. It does not mean PCM is validated.

| Article | Subject | Software requirement | Status | Where | Main checks |
|---|---|---|---|---|---|
| 1 | Definition | The software conforms to the Charter | Implemented | docs/01, whole package | whole suite |
| 2 | Accreditation and law | Reuse existing evidence, never collect twice, record conflicts | Partly implemented | services/evidence.py ingest, services/importing.py. No live connection | `test_import_is_idempotent_and_never_replaces_a_person` |
| 3 | Status of PCM | Never presented as validated | Implemented | web/templates/base.html banner, frames.status | manual review |
| 4 | Commitments | Every result traces to evidence, rule and person | Tested | services/compute.py rebuild, services/audit.py | `test_every_stored_score_can_be_rebuilt_and_a_change_shows` |
| 5 | Burden | Reporting time measured before and after a pilot | Partly implemented | Evidence.seconds measures each entry, shown only for three people or more. The comparison before and after needs a pilot | `tests_pg/test_more.py` |
| 6 | Hierarchy | One tree, one owning unit for each KPI, overlays never rescore | Partly implemented | models.Unit, services/setup.py, web/admin.py. No overlays | `test_roll_up`, `test_a_new_department_starts_complete_and_only_next_cycle` |
| 7 | Five pillars | Fixed set of five | Tested | domain/frame.py PILLARS | `test_weights` |
| 8 | Two parts of Safety | Gate apart from Safety Performance, late response is the breach | Tested | services/gate.py, services/events.py | `test_gate_follows_the_clock`, `test_a_lapsed_licence_is_a_breach` |
| 9 | Evidence chain | Each link is a separate record with source, author and time | Tested | models.py, services/evidence.py | `test_entry_then_check_by_another_person` |
| 10 | Trust tiers | Four tiers, lower tiers widen the band | Tested | domain/measure.py evaluate | `test_lower_trust_widens` |
| 11 | Metric specification | No approved specification, no score | Implemented | models.MetricSpec, required by Indicator | `test_measure_kinds` |
| 12 | Missing data | Four states, missing never poor, 80% rule, controlled not applicable | Tested | domain/ggb.py, services/changes.py | `test_completeness_and_not_applicable`, `test_not_applicable_leaves_the_sum_and_expires` |
| 13 | Variation | Only signals trigger attention | Partly implemented | domain/spc.py. Blending for small units not built | `test_ordinary_variation_raises_no_change_item` |
| 14 | Choice of KPIs | Core set and unscored basket | Partly implemented | Indicator.core, Indicator.held_out, services/setup.py. The unscored basket cannot be extended on screen | `test_a_local_indicator_counts_at_home_and_never_between_hospitals`, `test_a_core_indicator_reaches_every_department_of_its_kind` |
| 15 | Fair comparison | Floor and target, adjusted beside group results, under 20 pooled | Partly implemented | domain/measure.py attainment. Risk adjustment and group views not built | `test_attainment_and_state_agree` |
| 16 | Judgement | Owner signs, may disagree, cannot change | Tested | services/judging.py | `test_signing_and_disagreement` |
| 17 | Gate and grade | Geometric mean, floor rule, gate first ranking | Tested | domain/ggb.py | `test_dominance`, `test_floor_rule_always_holds_the_grade`, `test_no_grade_buys_back_a_breach` |
| 18 | Band | Five steps, provisional until signed off | Partly implemented | domain/ggb.py, domain/intervals.py. Sign off and coverage check open | `test_grade_lies_inside_its_band_and_missing_widens` |
| 19 | Weights | League and Management apart, next cycle, sensitivity stated | Tested | services/changes.py, domain/ggb.py | `test_approved_weights_apply_from_the_next_cycle_to_the_management_view_only`, `test_ranking_sensitivity` |
| 20 | Rolling up | Pillar by pillar, adjustments 0.5 to 2, unadjusted shown | Tested | domain/ggb.py roll_up | `test_roll_up_is_not_an_average_of_grades_and_shows_capped_units`, `test_adjustment_limits` |
| 21 | Display | Grade never alone, traceable | Implemented | templates/_m.html trio, score page | manual review |
| 22 | Over time | Versioned frame, recalculated or break marked | Partly implemented | models.Frame, fingerprint. Recalculation under a new frame not built | `test_tampering_with_the_frame_stops_scoring` |
| 23 | Authority | Powers of each role | Tested | services/access.py | `test_nobody_approves_their_own_and_only_the_named_role_decides`, `test_staff_never_see_a_score` |
| 24 | Separate duties | Four named people, no self approval | Tested | models.Kpi, services/changes.py | `test_only_the_assigned_person_and_open_periods` |
| 25 | Change control | Request, approval, reason, next cycle | Tested | services/changes.py | `test_approved_weights_apply_from_the_next_cycle_to_the_management_view_only` |
| 26 | Gaming | Locked history, audits, cross checks, anomaly alerts | Partly implemented | services/audit.py, services/sampling.py, migration 0002. Figures to audit are drawn. Findings cannot be recorded yet, see OQ 12 | `test_audit_chain_shows_edits_and_removals` |
| 27 | Just culture | Reports never lower a result, no ranking of staff | Tested | domain/ggb.py standing_key | `test_reporting_an_open_event_never_changes_standing` |
| 28 | Governance intelligence | Each item states change, evidence, owner, deadline, decision | Tested | services/intelligence.py | `test_attention_puts_breaches_first_and_changes_no_score` |
| 29 | CARE | Closes only on a confirmed signal, late actions escalate | Tested | services/intelligence.py measure_again | `test_care_closes_only_on_measurement` |
| 30 | AI | Suggest only | Planned | no AI component exists | none |
| 31 | Certification | None before the Standards Board | Not software | no such feature | none |
| 32 | Personal data | Case reference only, access by role | Partly implemented | Observation.case_ref, services/access.py, services/notes.py, migration 0005. Legal review open | `test_scope_stops_at_the_hospital`, `test_another_organisation_is_invisible` |
| 33 | Pilot | Registered protocol, shadow mode | Not software | protocol to be written in stage 2 | none |
| 34 | Amendment | By the Standards Board | Not software | none | none |
| 35 | Companion documents | Written and subordinate to the Charter | Not software | docs/17 | none |
