"""Department and KPI catalogue for a full hospital.

Sources and classes (every KPI carries one):
  NABH    One of the 32 organisational KPIs in the NABH Hospital Accreditation
          Standard, 6th edition (Jan 2025), PSQ chapter KPI annexure. Numbered
          as published; names shortened. Verify wording against the official
          NABH guidebook before use with a real hospital.
  NABH-S  One of the 18 NABH 6th-edition speciality indicators.
  Core    A widely used clinical or operational indicator from a named
          guideline (e.g. door-to-balloon, ACC/AHA) or common practice.
  Hosp    Hospital-defined: set by the HOD and quality head for local priorities.

Targets and safe limits are ILLUSTRATIVE starting points for a demo. NABH
prescribes what to measure, not most targets; each hospital ratifies its own.

Tuple: (code, name, pillar, unit, target, floor, min_volume, aggregation,
        entries_per_day, class, reference)
"""
from __future__ import annotations

from typing import TypedDict

S, C, O, E, F = "safety", "clinical", "operations", "experience", "finance"

TEMPLATE_WEIGHTS = {
    "critical_care":    {S: .35, C: .30, O: .15, E: .10, F: .10},
    "clinical_ward":    {S: .30, C: .30, O: .20, E: .10, F: .10},
    "clinical_support": {S: .30, C: .20, O: .30, E: .10, F: .10},
    "non_clinical":     {S: .10, O: .40, E: .25, F: .25},
}
TEMPLATE_LABELS = {
    "critical_care": "Critical care",
    "clinical_ward": "Clinical specialities",
    "clinical_support": "Diagnostics and clinical support",
    "non_clinical": "Operations and administration",
}

W = 0.25   # roughly weekly audit / computed rate
D = 1.0    # daily
M = 0.1    # a few a month

# Shared KPIs reused by many clinical departments
HH = ("Hand hygiene compliance (audit)", S, "%", 90, 60, 2, "mean", W, "NABH", "NABH KPI 17")
PSAT = ("Patient satisfaction (discharge survey)", E, "%", 90, 70, 2, "mean", W, "Hosp", "Hospital survey")
LOS = ("Average length of stay vs case-mix norm", O, "%", 100, 130, 2, "mean", W, "Hosp", "Case-mix adjusted")
BILL = ("Bills finalised within 24 h of discharge", F, "%", 98, 85, 2, "mean", W, "Hosp", "Revenue cycle")
STAFF = ("Shifts meeting planned staffing", E, "%", 95, 75, 2, "mean", W, "Hosp", "Nursing roster")

DEPARTMENTS: dict[str, dict] = {
    # ------------------------------------------------------------ critical care
    "Emergency and Trauma": {"t": "critical_care", "tier": 3, "code": "ER", "kpis": [
        ("Time taken for triage", S, "min", 5, 15, 5, "median", D, "NABH-S", "NABH Em1"),
        ("Return to emergency within 72 h with similar complaints", C, "%", 1, 3, 5, "mean", D, "NABH", "NABH KPI 11"),
        ("Door-to-balloon time, primary PCI", C, "min", 90, 150, 2, "median", M, "Core", "ACC/AHA STEMI guideline"),
        ("Door-to-ECG for chest pain", C, "min", 10, 30, 5, "median", D, "Core", "ACC/AHA chest pain guideline"),
        ("Sepsis antibiotics within 1 hour", C, "%", 90, 50, 3, "mean", W, "Core", "Surviving Sepsis Campaign"),
        ("Door-to-doctor time", O, "min", 15, 45, 5, "median", D, "Hosp", "ED throughput"),
        ("Admitted patients moved to ward within 2 h", O, "%", 90, 60, 5, "mean", D, "Hosp", "ED boarding"),
        ("Left against medical advice", E, "%", 1, 3, 5, "mean", D, "Hosp", "ED experience"),
        HH, STAFF, BILL]},
    "Medical ICU": {"t": "critical_care", "tier": 2, "code": "MICU", "kpis": [
        ("Standardised mortality ratio (APACHE)", C, "ratio", 0.9, 1.3, 2, "mean", W, "NABH", "NABH KPI 9"),
        ("Return to ICU within 48 h", C, "%", 2, 6, 2, "mean", W, "NABH", "NABH KPI 10"),
        ("Sepsis patients receiving Hour-1 bundle", C, "%", 90, 60, 2, "mean", W, "NABH-S", "NABH Se1"),
        ("VAP per 1,000 ventilator days", S, "rate", 2, 8, 2, "mean", W, "NABH", "NABH KPI 15"),
        ("CLABSI per 1,000 line days", S, "rate", 1, 4, 2, "mean", W, "NABH", "NABH KPI 16"),
        ("CAUTI per 1,000 catheter days", S, "rate", 1, 4, 2, "mean", W, "NABH", "NABH KPI 14"),
        ("Unplanned re-intubation within 48 h", S, "%", 2, 6, 2, "mean", W, "Core", "Critical care practice"),
        HH, ("ICU bed turnaround time", O, "min", 60, 180, 5, "median", D, "Hosp", "Bed management"),
        ("Family briefed within 24 h of admission", E, "%", 95, 70, 5, "mean", D, "Hosp", "Family communication"), BILL]},
    "Surgical ICU": {"t": "critical_care", "tier": 2, "code": "SICU", "kpis": [
        ("Return to ICU within 48 h", C, "%", 2, 6, 2, "mean", W, "NABH", "NABH KPI 10"),
        ("Post-operative sepsis rate", C, "%", 1, 4, 2, "mean", W, "Core", "Surgical outcomes"),
        ("CLABSI per 1,000 line days", S, "rate", 1, 4, 2, "mean", W, "NABH", "NABH KPI 16"),
        ("VAP per 1,000 ventilator days", S, "rate", 2, 8, 2, "mean", W, "NABH", "NABH KPI 15"),
        HH, ("ICU bed turnaround time", O, "min", 60, 180, 5, "median", D, "Hosp", "Bed management"),
        ("Family briefed within 24 h of admission", E, "%", 95, 70, 5, "mean", D, "Hosp", "Family communication"), BILL]},
    "Cardiac ICU": {"t": "critical_care", "tier": 2, "code": "CCU", "kpis": [
        ("In-hospital mortality, acute MI", C, "%", 5, 10, 2, "mean", W, "Core", "NCDR / ACC benchmark"),
        ("Return to ICU within 48 h", C, "%", 2, 6, 2, "mean", W, "NABH", "NABH KPI 10"),
        ("CLABSI per 1,000 line days", S, "rate", 1, 4, 2, "mean", W, "NABH", "NABH KPI 16"),
        HH, ("Arrhythmia alarms acknowledged within 2 min", S, "%", 95, 75, 3, "mean", W, "Hosp", "Alarm safety"),
        ("ICU bed turnaround time", O, "min", 60, 180, 5, "median", D, "Hosp", "Bed management"), STAFF, BILL]},
    "Neonatal ICU": {"t": "critical_care", "tier": 2, "code": "NICU", "kpis": [
        ("Neonatal late-onset sepsis per 1,000 patient days", S, "rate", 2, 8, 2, "mean", W, "Core", "Vermont Oxford Network"),
        ("Breast milk feeding at discharge", C, "%", 80, 50, 2, "mean", W, "Core", "WHO / IAP"),
        ("Hypothermia on admission (<36.5 °C)", C, "%", 5, 20, 2, "mean", W, "Core", "WHO newborn care"),
        HH, ("ROP screening done on time", C, "%", 100, 80, 2, "mean", W, "Core", "National ROP guideline"),
        ("Parents counselled daily", E, "%", 95, 70, 3, "mean", W, "Hosp", "Family-centred care"), BILL]},
    "Paediatric ICU": {"t": "critical_care", "tier": 3, "code": "PICU", "kpis": [
        ("PICU mortality (PIM-adjusted ratio)", C, "ratio", 0.9, 1.3, 2, "mean", W, "Core", "PIM3"),
        ("Unplanned extubation per 100 ventilator days", S, "rate", 0.5, 2, 2, "mean", W, "Core", "Paediatric critical care"),
        HH, ("CLABSI per 1,000 line days", S, "rate", 1, 4, 2, "mean", W, "NABH", "NABH KPI 16"),
        ("Parents counselled daily", E, "%", 95, 70, 3, "mean", W, "Hosp", "Family-centred care"), BILL]},
    # ------------------------------------------------------- clinical specialities
    "Internal Medicine": {"t": "clinical_ward", "tier": 1, "code": "MED", "kpis": [
        ("Time for initial assessment of in-patients", C, "min", 30, 120, 5, "median", D, "NABH", "NABH KPI 1"),
        ("30-day readmission rate", C, "%", 5, 12, 2, "mean", W, "Core", "CMS readmissions"),
        ("Hospital-acquired pressure ulcers per 1,000 patient days", S, "rate", 0.5, 3, 2, "mean", W, "NABH", "NABH KPI 12"),
        ("Patient falls per 1,000 patient days", S, "rate", 0.5, 2, 2, "mean", W, "NABH", "NABH KPI 28"),
        HH, LOS, PSAT, BILL]},
    "General Surgery": {"t": "clinical_ward", "tier": 1, "code": "GS", "kpis": [
        ("Surgical site infection rate", S, "%", 1, 4, 2, "mean", W, "NABH", "NABH KPI 13"),
        ("Bile duct injury in laparoscopic cholecystectomy", S, "%", 0.2, 1, 2, "mean", M, "NABH-S", "NABH S1"),
        ("Unplanned return to OT", C, "%", 1, 4, 2, "mean", W, "NABH", "NABH KPI 6"),
        ("30-day readmission after surgery", C, "%", 4, 10, 2, "mean", W, "Core", "Surgical outcomes"),
        LOS, PSAT, BILL]},
    "Cardiology and Cath Lab": {"t": "clinical_ward", "tier": 2, "code": "CARD", "kpis": [
        ("STEMI door-to-balloon within 90 min", C, "%", 90, 60, 2, "mean", M, "NABH-S", "NABH C2"),
        ("Beta-blocker at discharge, heart failure with reduced EF", C, "%", 95, 70, 2, "mean", W, "NABH-S", "NABH C1"),
        ("Contrast-induced kidney injury after angiography", S, "%", 3, 10, 2, "mean", W, "Core", "NCDR CathPCI"),
        ("Vascular access-site complications", S, "%", 1, 4, 2, "mean", W, "Core", "NCDR CathPCI"),
        ("Cath lab first-case on-time start", O, "%", 90, 60, 3, "mean", W, "Hosp", "Cath lab efficiency"),
        PSAT, BILL]},
    "Cardiothoracic Surgery": {"t": "clinical_ward", "tier": 3, "code": "CTVS", "kpis": [
        ("CABG 30-day mortality", C, "%", 2, 5, 2, "mean", M, "Core", "STS benchmark"),
        ("Deep sternal wound infection", S, "%", 0.5, 2, 2, "mean", M, "Core", "STS benchmark"),
        ("Re-exploration for bleeding", S, "%", 2, 6, 2, "mean", M, "Core", "STS benchmark"),
        LOS, PSAT, BILL]},
    "Neurology and Stroke": {"t": "clinical_ward", "tier": 2, "code": "NEU", "kpis": [
        ("Stroke door-to-needle within 60 min", C, "%", 85, 50, 2, "mean", M, "NABH-S", "NABH N1"),
        ("Dysphagia screen before oral intake", S, "%", 95, 70, 2, "mean", W, "Core", "AHA stroke guideline"),
        ("Patient falls per 1,000 patient days", S, "rate", 0.5, 2, 2, "mean", W, "NABH", "NABH KPI 28"),
        LOS, PSAT, BILL]},
    "Neurosurgery": {"t": "clinical_ward", "tier": 2, "code": "NSX", "kpis": [
        ("Surgical site infection rate", S, "%", 1, 4, 2, "mean", W, "NABH", "NABH KPI 13"),
        ("Unplanned return to OT", C, "%", 2, 5, 2, "mean", W, "NABH", "NABH KPI 6"),
        ("CSF leak after cranial surgery", C, "%", 2, 6, 2, "mean", M, "Core", "Neurosurgical outcomes"),
        LOS, PSAT, BILL]},
    "Orthopaedics and Joint Replacement": {"t": "clinical_ward", "tier": 1, "code": "ORT", "kpis": [
        ("Surgical site infection, joint replacement", S, "%", 0.5, 2, 2, "mean", W, "NABH", "NABH KPI 13"),
        ("VTE prophylaxis given after arthroplasty", S, "%", 98, 80, 2, "mean", W, "Core", "NICE NG89"),
        ("Hip fracture surgery within 48 h", C, "%", 90, 60, 2, "mean", W, "Core", "NICE CG124"),
        ("Patient falls per 1,000 patient days", S, "rate", 0.5, 2, 2, "mean", W, "NABH", "NABH KPI 28"),
        LOS, PSAT, BILL]},
    "Obstetrics and Gynaecology": {"t": "clinical_ward", "tier": 1, "code": "OBG", "kpis": [
        ("Spontaneous perineal tear rate", C, "%", 2, 6, 2, "mean", W, "NABH-S", "NABH O1"),
        ("Primary caesarean rate (NTSV)", C, "%", 25, 45, 2, "mean", W, "Core", "Robson group 1 / WHO"),
        ("Post-partum haemorrhage", S, "%", 2, 6, 2, "mean", W, "Core", "WHO / LaQshya"),
        ("Partograph used in labour", S, "%", 100, 80, 3, "mean", W, "Core", "LaQshya"),
        HH, PSAT, BILL]},
    "Paediatrics": {"t": "clinical_ward", "tier": 1, "code": "PED", "kpis": [
        ("Bronchiolitis treated inappropriately", C, "%", 5, 20, 2, "mean", W, "NABH-S", "NABH P1"),
        ("Immunisation given before discharge (newborns)", C, "%", 98, 80, 2, "mean", W, "Core", "National Immunisation Schedule"),
        ("Weight-based dose checked by second nurse", S, "%", 100, 85, 3, "mean", W, "Hosp", "Paediatric medication safety"),
        HH, PSAT, BILL]},
    "Oncology": {"t": "clinical_ward", "tier": 2, "code": "ONC", "kpis": [
        ("Treatment started after tumour board", C, "%", 95, 70, 2, "mean", W, "NABH-S", "NABH On1"),
        ("Chemotherapy order double-checked", S, "%", 100, 90, 3, "mean", W, "Core", "ASCO/ONS safety standard"),
        ("Febrile neutropenia antibiotics within 1 h", C, "%", 90, 60, 2, "mean", W, "Core", "ESMO / IDSA"),
        ("Days from diagnosis to first treatment", O, "days", 14, 35, 2, "median", W, "Hosp", "Cancer pathway"),
        PSAT, BILL]},
    "Nephrology and Dialysis": {"t": "clinical_ward", "tier": 1, "code": "NEP", "kpis": [
        ("Dialysis patients at target haemoglobin", C, "%", 80, 50, 2, "mean", W, "NABH-S", "NABH Ne1"),
        ("Dialysis adequacy (Kt/V ≥ 1.2)", C, "%", 90, 60, 2, "mean", W, "Core", "KDOQI"),
        ("Dialysis catheter bloodstream infection per 1,000 days", S, "rate", 1, 4, 2, "mean", W, "Core", "CDC Dialysis Event"),
        ("Dialysis sessions started on time", O, "%", 95, 75, 5, "mean", D, "Hosp", "Unit efficiency"), PSAT, BILL]},
    "Urology": {"t": "clinical_ward", "tier": 2, "code": "URO", "kpis": [
        ("Surgical site infection rate", S, "%", 1, 4, 2, "mean", W, "NABH", "NABH KPI 13"),
        ("Unplanned return to OT", C, "%", 1, 4, 2, "mean", W, "NABH", "NABH KPI 6"),
        ("Stone-free rate after PCNL", C, "%", 85, 65, 2, "mean", M, "Core", "EAU guideline"), LOS, PSAT, BILL]},
    "Gastroenterology and Endoscopy": {"t": "clinical_ward", "tier": 2, "code": "GAS", "kpis": [
        ("Colonoscopy patients sedated", E, "%", 80, 50, 2, "mean", W, "NABH-S", "NABH G1"),
        ("Caecal intubation rate", C, "%", 95, 85, 2, "mean", W, "Core", "ASGE quality indicators"),
        ("Adenoma detection rate", C, "%", 25, 15, 2, "mean", W, "Core", "ASGE quality indicators"),
        ("Endoscope reprocessing audit passed", S, "%", 100, 90, 2, "mean", W, "Core", "Infection control"), BILL]},
    "Pulmonology": {"t": "clinical_ward", "tier": 2, "code": "PUL", "kpis": [
        ("COPD action plan given at discharge", C, "%", 90, 60, 2, "mean", W, "NABH-S", "NABH Re1"),
        ("Inhaler technique checked before discharge", C, "%", 90, 60, 2, "mean", W, "Core", "GOLD"),
        HH, LOS, PSAT, BILL]},
    "Endocrinology and Diabetes": {"t": "clinical_ward", "tier": 3, "code": "END", "kpis": [
        ("Hypoglycaemic in-patients reaching target glucose", C, "%", 90, 60, 2, "mean", W, "NABH-S", "NABH E1"),
        ("HbA1c checked in diabetic admissions", C, "%", 95, 70, 2, "mean", W, "Core", "ADA Standards of Care"),
        ("Insulin errors per 1,000 doses", S, "rate", 1, 5, 2, "mean", W, "Hosp", "Medication safety"), PSAT, BILL]},
    "Ophthalmology": {"t": "clinical_ward", "tier": 2, "code": "OPH", "kpis": [
        ("Post-operative endophthalmitis", S, "%", 0.05, 0.3, 2, "mean", M, "NABH-S", "NABH Op1"),
        ("Cataract surgery best-corrected vision 6/12 or better", C, "%", 90, 70, 2, "mean", W, "Core", "WHO cataract outcome"),
        ("Wrong-lens / wrong-eye events", S, "count", 0, 1, 1, "mean", M, "Core", "WHO safe surgery"), PSAT, BILL]},
    "ENT": {"t": "clinical_ward", "tier": 2, "code": "ENT", "kpis": [
        ("Post-tonsillectomy haemorrhage", S, "%", 2, 5, 2, "mean", M, "Core", "ENT UK audit"),
        ("Unplanned return to OT", C, "%", 1, 4, 2, "mean", W, "NABH", "NABH KPI 6"), PSAT, BILL]},
    "Physical Medicine and Rehabilitation": {"t": "clinical_ward", "tier": 2, "code": "REH", "kpis": [
        ("Functional gain after rehabilitation (FIM)", C, "points", 20, 8, 2, "mean", W, "NABH-S", "NABH R1"),
        ("Therapy sessions delivered as planned", O, "%", 90, 65, 3, "mean", W, "Hosp", "Rehab delivery"),
        ("Patient falls per 1,000 patient days", S, "rate", 0.5, 2, 2, "mean", W, "NABH", "NABH KPI 28"), PSAT]},
    "Organ Transplant": {"t": "clinical_ward", "tier": 3, "code": "TX", "kpis": [
        ("One-year graft survival, kidney", C, "%", 95, 85, 1, "mean", M, "Core", "SRTR benchmark"),
        ("Transplant committee approval documented", S, "%", 100, 95, 1, "mean", M, "Core", "THOA 1994 / NOTTO"),
        ("Post-transplant infection within 90 days", S, "%", 10, 25, 1, "mean", M, "Core", "Transplant outcomes"), BILL]},
    "Psychiatry": {"t": "clinical_ward", "tier": 3, "code": "PSY", "kpis": [
        ("Restraint episodes per 1,000 patient days", S, "rate", 2, 8, 2, "mean", W, "Core", "Mental Healthcare Act 2017"),
        ("Suicide-risk screen at admission", S, "%", 100, 85, 2, "mean", W, "Core", "NICE CG16"),
        ("30-day readmission", C, "%", 8, 18, 2, "mean", W, "Core", "Mental health outcomes"), PSAT]},
    # ------------------------------------------------- diagnostics and support
    "Operation Theatres and Anaesthesia": {"t": "clinical_support", "tier": 1, "code": "OT", "kpis": [
        ("Surgical safety checklist adherence", S, "%", 100, 90, 5, "mean", D, "NABH", "NABH KPI 7"),
        ("Surgical prophylaxis within the right time", S, "%", 95, 75, 5, "mean", D, "NABH", "NABH KPI 18"),
        ("Unplanned return to OT", C, "%", 1, 4, 5, "mean", D, "NABH", "NABH KPI 6"),
        ("Rescheduling of surgeries", O, "%", 3, 10, 5, "mean", D, "NABH", "NABH KPI 19"),
        ("Anaesthesia adverse events per 1,000 cases", S, "rate", 1, 5, 2, "mean", W, "Core", "ISA / WHO"),
        ("First-case on-time start", O, "%", 90, 60, 5, "mean", D, "Hosp", "OT utilisation"),
        ("OT utilisation", F, "%", 80, 55, 5, "mean", D, "Hosp", "OT utilisation")]},
    "Laboratory Medicine": {"t": "clinical_support", "tier": 1, "code": "LAB", "kpis": [
        ("Reporting errors per 1,000 investigations", S, "rate", 1, 5, 5, "mean", D, "NABH", "NABH KPI 2"),
        ("POCT results leading to clinical intervention", C, "%", 90, 60, 2, "mean", W, "NABH-S", "NABH B1"),
        ("Critical values called within 30 min", S, "%", 100, 85, 5, "mean", D, "Core", "CAP / ISO 15189"),
        ("Waiting time for diagnostics (lab)", O, "min", 30, 90, 5, "median", D, "NABH", "NABH KPI 23"),
        ("Routine report turnaround within 4 h", O, "%", 95, 75, 5, "mean", D, "Hosp", "Lab TAT"),
        ("Sample rejection rate", O, "%", 1, 3, 5, "mean", D, "Core", "ISO 15189"), BILL]},
    "Radiology and Imaging": {"t": "clinical_support", "tier": 1, "code": "RAD", "kpis": [
        ("Adherence to safety precautions in diagnostics", S, "%", 100, 85, 3, "mean", W, "NABH", "NABH KPI 3"),
        ("Reporting errors per 1,000 investigations", S, "rate", 1, 5, 5, "mean", D, "NABH", "NABH KPI 2"),
        ("IV contrast extravasation", S, "%", 0.1, 0.5, 2, "mean", W, "NABH-S", "NABH Ra1"),
        ("Waiting time for diagnostics (imaging)", O, "min", 45, 120, 5, "median", D, "NABH", "NABH KPI 23"),
        ("CT/MRI reported within 24 h", O, "%", 95, 75, 5, "mean", D, "Hosp", "Imaging TAT"), BILL]},
    "Nuclear Medicine": {"t": "clinical_support", "tier": 3, "code": "NM", "kpis": [
        ("Adverse reactions to radiopharmaceuticals", S, "%", 0.1, 0.5, 2, "mean", M, "NABH-S", "NABH NM1"),
        ("AERB dose records complete", S, "%", 100, 95, 2, "mean", W, "Core", "AERB regulation"),
        ("PET-CT reported within 24 h", O, "%", 95, 75, 2, "mean", W, "Hosp", "Imaging TAT")]},
    "Blood Centre and Transfusion Medicine": {"t": "clinical_support", "tier": 1, "code": "BB", "kpis": [
        ("Transfusion reactions", S, "%", 0.2, 1, 3, "mean", W, "NABH", "NABH KPI 8"),
        ("Turnaround time for issue of blood", O, "min", 45, 90, 5, "median", D, "NABH", "NABH KPI 20"),
        ("Blood units wasted (expired/discarded)", F, "%", 2, 6, 2, "mean", W, "Core", "NBTC guideline"),
        ("Cross-match to transfusion ratio", O, "ratio", 1.5, 2.5, 2, "mean", W, "Core", "C:T ratio")]},
    "Pharmacy": {"t": "clinical_support", "tier": 1, "code": "PHA", "kpis": [
        ("Incidence of medication errors", S, "%", 0.5, 2, 5, "mean", D, "NABH", "NABH KPI 4"),
        ("In-patients developing adverse drug reactions", S, "%", 0.5, 2, 3, "mean", W, "NABH", "NABH KPI 5"),
        ("Stock-outs of emergency medications", O, "count", 0, 3, 1, "mean", W, "NABH", "NABH KPI 26"),
        ("Safe and rational prescriptions (OPD audit)", C, "%", 95, 75, 3, "mean", W, "NABH", "NABH KPI 32"),
        ("High-alert drugs double-checked", S, "%", 100, 90, 3, "mean", W, "Core", "ISMP"),
        ("Near-expiry stock value", F, "%", 1, 4, 2, "mean", W, "Hosp", "Inventory")]},
    "Nursing Services": {"t": "clinical_support", "tier": 1, "code": "NUR", "kpis": [
        ("Nurse-patient ratio met (wards and ICU)", S, "%", 95, 70, 5, "mean", D, "NABH", "NABH KPI 21"),
        ("Appropriate handovers at shift change", S, "%", 95, 75, 3, "mean", W, "NABH", "NABH KPI 31"),
        ("Patient falls per 1,000 patient days", S, "rate", 0.5, 2, 2, "mean", W, "NABH", "NABH KPI 28"),
        ("Pressure ulcers per 1,000 patient days", S, "rate", 0.5, 3, 2, "mean", W, "NABH", "NABH KPI 12"),
        ("Time for initial nursing assessment", C, "min", 30, 120, 5, "median", D, "NABH", "NABH KPI 1"),
        ("Nurse attrition (annualised)", E, "%", 15, 35, 1, "mean", M, "Hosp", "Workforce")]},
    "Infection Prevention and Control": {"t": "clinical_support", "tier": 1, "code": "IPC", "kpis": [
        ("Hand hygiene compliance (hospital-wide)", S, "%", 90, 60, 3, "mean", W, "NABH", "NABH KPI 17"),
        ("Needlestick injuries per 1,000 occupied beds", S, "rate", 2, 8, 1, "mean", W, "NABH", "NABH KPI 30"),
        ("CAUTI per 1,000 catheter days (hospital)", S, "rate", 1, 4, 2, "mean", W, "NABH", "NABH KPI 14"),
        ("Surgical site infection rate (hospital)", S, "%", 1, 4, 2, "mean", W, "NABH", "NABH KPI 13"),
        ("Antibiotic stewardship audit compliance", C, "%", 90, 60, 2, "mean", W, "Core", "ICMR AMSP"),
        ("Biomedical waste segregation compliance", S, "%", 100, 85, 2, "mean", W, "Core", "BMW Rules 2016")]},
    "CSSD": {"t": "clinical_support", "tier": 1, "code": "CSSD", "kpis": [
        ("Biological indicator failures", S, "%", 0, 1, 2, "mean", W, "Core", "Sterilisation validation"),
        ("Instrument sets returned incomplete", O, "%", 1, 4, 3, "mean", W, "Hosp", "Instrument tracking"),
        ("Sets delivered on time to OT", O, "%", 98, 85, 5, "mean", D, "Hosp", "OT support")]},
    "Clinical Nutrition and Dietetics": {"t": "clinical_support", "tier": 1, "code": "DIE", "kpis": [
        ("Nutrition screening within 24 h of admission", C, "%", 95, 70, 5, "mean", D, "Core", "ESPEN / NABH COP"),
        ("Diet errors per 1,000 meals", S, "rate", 1, 5, 3, "mean", W, "Hosp", "Food safety"),
        ("Food satisfaction score", E, "%", 85, 60, 2, "mean", W, "Hosp", "Patient feedback")]},
    "Medical Records": {"t": "clinical_support", "tier": 1, "code": "MRD", "kpis": [
        ("Records with incomplete or improper consent", S, "%", 1, 5, 3, "mean", W, "NABH", "NABH KPI 25"),
        ("Discharge summaries completed within 24 h", O, "%", 95, 75, 5, "mean", D, "Hosp", "Documentation"),
        ("Records retrieved within 30 min on request", O, "%", 95, 75, 3, "mean", W, "Hosp", "Records service")]},
    # ------------------------------------------------- operations and administration
    "Outpatient Services": {"t": "non_clinical", "tier": 1, "code": "OPD", "kpis": [
        ("Waiting time for outpatient consultation", O, "min", 15, 45, 5, "median", D, "NABH", "NABH KPI 22"),
        ("OPD patient satisfaction", E, "%", 90, 70, 3, "mean", W, "Hosp", "Patient survey"),
        ("Appointment no-show rate", O, "%", 8, 20, 5, "mean", D, "Hosp", "Access"),
        ("OPD revenue vs budget", F, "%", 100, 85, 2, "mean", W, "Hosp", "Finance")]},
    "Admissions and Front Office": {"t": "non_clinical", "tier": 1, "code": "ADM", "kpis": [
        ("Time taken for discharge", O, "min", 120, 240, 5, "median", D, "NABH", "NABH KPI 24"),
        ("Admission completed within 30 min", O, "%", 90, 65, 5, "mean", D, "Hosp", "Patient flow"),
        ("Front-office courtesy score", E, "%", 90, 70, 2, "mean", W, "Hosp", "Patient survey"),
        ("Patient identification wristband audit", S, "%", 100, 90, 2, "mean", W, "Core", "WHO patient safety solution 2")]},
    "Billing and Revenue Cycle": {"t": "non_clinical", "tier": 1, "code": "BIL", "kpis": [
        ("Bills finalised within 24 h of discharge", F, "%", 98, 85, 5, "mean", D, "Hosp", "Revenue cycle"),
        ("Billing errors found after discharge", O, "%", 1, 4, 3, "mean", W, "Hosp", "Revenue integrity"),
        ("Accounts receivable days", F, "days", 45, 90, 1, "mean", W, "Hosp", "Working capital"),
        ("Billing complaints per 1,000 discharges", E, "rate", 2, 10, 2, "mean", W, "Hosp", "Patient relations")]},
    "Insurance and TPA Desk": {"t": "non_clinical", "tier": 1, "code": "TPA", "kpis": [
        ("Cashless pre-authorisation within 2 h", O, "%", 90, 60, 5, "mean", D, "Core", "IRDAI health insurance regulations"),
        ("Claim denials", F, "%", 3, 10, 2, "mean", W, "Hosp", "Revenue integrity"),
        ("Insurance discharge approval within 3 h", O, "%", 90, 60, 5, "mean", D, "Core", "IRDAI master circular")]},
    "Human Resources": {"t": "non_clinical", "tier": 1, "code": "HR", "kpis": [
        ("Staff credentialing and privileging current", S, "%", 100, 90, 1, "mean", W, "Core", "NABH HRM chapter"),
        ("Mandatory training completed (BLS, fire, IPC)", S, "%", 95, 75, 2, "mean", W, "Core", "NABH HRM chapter"),
        ("Employee satisfaction", E, "%", 80, 55, 1, "mean", M, "Hosp", "Staff survey"),
        ("Vacancy fill time", O, "days", 30, 75, 1, "mean", W, "Hosp", "Workforce")]},
    "Facilities, Engineering and Biomedical": {"t": "non_clinical", "tier": 1, "code": "FMS", "kpis": [
        ("Planned preventive maintenance done on schedule", S, "%", 98, 80, 2, "mean", W, "Core", "NABH FMS chapter"),
        ("Critical equipment uptime", O, "%", 98, 90, 3, "mean", W, "Hosp", "Biomedical"),
        ("Medical gas / power failure incidents", S, "count", 0, 2, 1, "mean", M, "Core", "NABH FMS chapter"),
        ("Energy cost per occupied bed", F, "INR k", 9, 14, 1, "mean", W, "Hosp", "Sustainability")]},
    "Housekeeping and Linen": {"t": "non_clinical", "tier": 1, "code": "HK", "kpis": [
        ("Discharge-to-bed-ready time", O, "min", 45, 120, 5, "median", D, "Hosp", "Bed management"),
        ("Cleanliness audit score", S, "%", 95, 75, 2, "mean", W, "Core", "Kayakalp"),
        ("Linen shortage incidents", O, "count", 0, 4, 1, "mean", W, "Hosp", "Supply")]},
    "Security and Fire Safety": {"t": "non_clinical", "tier": 1, "code": "SEC", "kpis": [
        ("Variations observed in mock drills", S, "count", 1, 6, 1, "mean", M, "NABH", "NABH KPI 27"),
        ("Fire equipment inspection current", S, "%", 100, 90, 1, "mean", W, "Core", "National Building Code"),
        ("Workplace violence incidents", S, "count", 0, 3, 1, "mean", M, "Hosp", "Staff safety")]},
    "IT and Digital Health": {"t": "non_clinical", "tier": 1, "code": "IT", "kpis": [
        ("HIS uptime", O, "%", 99.8, 98.5, 3, "mean", W, "Hosp", "IT service"),
        ("Data backup tested", S, "%", 100, 90, 1, "mean", W, "Core", "DPDP Act 2023 / ISO 27001"),
        ("Critical tickets resolved within 4 h", O, "%", 95, 70, 2, "mean", W, "Hosp", "IT service")]},
    "Purchase and Stores": {"t": "non_clinical", "tier": 1, "code": "SCM", "kpis": [
        ("Purchase orders delivered on time", O, "%", 95, 75, 2, "mean", W, "Hosp", "Supply chain"),
        ("Inventory days on hand", F, "days", 20, 45, 1, "mean", W, "Hosp", "Working capital"),
        ("Items stocked out", O, "count", 2, 10, 1, "mean", W, "Hosp", "Supply chain")]},
    "Marketing and Patient Relations": {"t": "non_clinical", "tier": 1, "code": "MK", "kpis": [
        ("New patient enquiries converted", F, "%", 30, 10, 1, "mean", W, "Hosp", "Growth"),
        ("Campaigns approved with compliance sign-off", S, "%", 100, 80, 1, "mean", W, "Core", "NMC / ASCI advertising code"),
        ("Complaints resolved within 7 days", E, "%", 95, 70, 2, "mean", W, "Core", "NABH PRE chapter"),
        ("Net promoter score", E, "score", 60, 20, 1, "mean", W, "Hosp", "Patient loyalty")]},
    "Quality and Patient Safety": {"t": "non_clinical", "tier": 1, "code": "QPS", "kpis": [
        ("Near misses as share of incidents reported", S, "%", 60, 30, 1, "mean", W, "NABH", "NABH KPI 29"),
        ("Incidents reported per 1,000 patient days", S, "rate", 20, 5, 1, "mean", W, "Core", "Reporting culture (higher is healthier)"),
        ("RCAs closed within 45 days", O, "%", 90, 60, 1, "mean", W, "Core", "NABH PSQ chapter"),
        ("KPI data submitted on time (hospital-wide)", O, "%", 95, 75, 2, "mean", W, "Hosp", "PCM completeness")]},
}

# Which departments a hospital has, by type. tier 1 = everywhere, 2 = multi-speciality and up, 3 = flagship only.
class HospitalType(TypedDict):
    label: str
    max_tier: int
    beds: tuple[int, int]


HOSPITAL_TYPES: dict[str, HospitalType] = {
    "flagship": {"label": "Tertiary / quaternary", "max_tier": 3, "beds": (450, 750)},
    "multi": {"label": "Multi-speciality", "max_tier": 2, "beds": (200, 420)},
    "secondary": {"label": "Secondary care", "max_tier": 1, "beds": (80, 190)},
}
SECONDARY_EXTRA = {"Emergency and Trauma", "Medical ICU"}  # every hospital needs these


def departments_for(kind: str) -> list[str]:
    mt = HOSPITAL_TYPES[kind]["max_tier"]
    return [n for n, d in DEPARTMENTS.items() if d["tier"] <= mt or (kind == "secondary" and n in SECONDARY_EXTRA)]


def counts() -> dict:
    ks = [k for d in DEPARTMENTS.values() for k in d["kpis"]]
    by: dict[str, int] = {}
    for k in ks:
        by[k[8]] = by.get(k[8], 0) + 1
    nabh = {k[9] for k in ks if k[8] == "NABH"}
    nabhs = {k[9] for k in ks if k[8] == "NABH-S"}
    return {"departments": len(DEPARTMENTS), "kpi_rows": len(ks), "by_class": by,
            "nabh_org_covered": len(nabh), "nabh_speciality_covered": len(nabhs)}
