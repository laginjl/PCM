# The AI coordinator and MedGemma

Status: **proposal-stage, simulated by default.** No AI model runs in the demo. The coordinator shows the same facts an AI would use, worded by fixed templates, and every screen says so.

## What the coordinator does

| Who | What it does for them |
|---|---|
| Group CEO, senior leadership | One list of what needs them today, inside their access only: overdue safety events, KPIs at their floor with no incident report, questions still unanswered. Each item has a button: open it, or ask the right person. |
| Hospital director | Adds the decisions waiting for them. For each HOD request it lists **points to weigh**: how the grade would move with the same data, whether the KPI is below target, a score-inflation warning when a weight is lowered on a failing KPI, how many requests that HOD has made in 90 days. |
| HOD | Who is behind on entries, with a one-click reminder; KPIs at the floor; questions to answer. |
| Staff | Entries due today and questions put to them. No scores. |
| Anyone asking a question | Suggests who should answer (the person who enters the data, or the HOD) and drafts the question. |
| Anyone reporting an incident | Suggests a priority (P1 to P4) from the description. The reporter chooses. |
| Anyone opening a KPI | "What changed": this month against last month, floor hits, corrections, late entries, who entered what. It ends with "These are patterns in the data, not proven causes." |

## What it can never do (enforced in code)

It never sets or changes a score, weight, target or floor; approves or refuses a request; approves N/A; waives or closes a safety gate; gives or removes access; certifies; or advises on an individual patient. A suggestion can only carry four kinds of button: open, ask, remind, report (`ALLOWED_ACTIONS` in `pcm/coordinator.py`). Anything else fails.

## How it stays honest

1. **Numbers come from the scoring engine, never from the model.** The engine builds the facts inside the asking person's access scope. The model only rewords them.
2. **Model output is checked.** If it contains a number that is not in the facts, or claims an action it cannot take ("I have approved…"), it is discarded and the plain wording is shown (`_new_numbers`, `_FORBIDDEN_CLAIMS`).
3. **Everything is logged.** Each suggestion is stored with the provider and model that wrote it (`ai_suggestions` table), and the person can mark it "not helpful".
4. **If the model is down, nothing breaks.** The engine's own wording is used.

## Running MedGemma for real

Research, December 2026 (verify before buying hardware):

- Google released **MedGemma 2** on 3 Dec 2026, built on Gemma 4, in two sizes: a 26B mixture-of-experts model (about 4B active) and **E4B**. Both take text and images and support tool calling. ([Google Research](https://research.google/blog/introducing-medgemma-2-our-most-capable-open-model-for-health-ai-developers/))
- Approximate memory: 26B in bfloat16 about 58 GB (one 80 GB GPU such as A100/H100); **E4B about 18 GB in bfloat16 (one 24 GB GPU such as L4 or RTX 4090)**, or 4 to 5 GB quantised.
- Both run under vLLM and Ollama, which serve an OpenAI-compatible API, on the hospital's own server or in a private cloud VPC.
- **Licence:** Health AI Developer Foundations terms of use plus a prohibited-use policy, not a standard open-source licence. Google states the models are not for direct clinical diagnosis or treatment decisions and need validation. The coordinator's job (wording governance facts, drafting questions) is outside clinical decision-making, but **a lawyer should confirm the terms allow commercial use inside PrecisionGate before any sale.**

Recommendation: start with **E4B on one 24 GB GPU per hospital (or per region)**. The coordinator only rewrites short governance text, so the larger model is not needed.

To connect it:

```bash
# on the hospital's server, for example with vLLM
vllm serve google/medgemma-2-e4b-it --port 8001     # model id: check the Hugging Face page
# then start PrecisionGate with
export PCM_AI_URL=http://localhost:8001/v1
export PCM_AI_MODEL=google/medgemma-2-e4b-it
```

## Privacy

- PrecisionGate stores no patient identifiers, only the hospital's own case number. The facts sent to the model are governance facts (KPI values, counts, names of staff, deadlines).
- With the model on the hospital's own server, nothing leaves the building. Do not point `PCM_AI_URL` at an outside service without the hospital's written approval and a DPDP Act review.
- Before a pilot: a data-protection impact note, the hospital's IT and ethics sign-off, and a test that staff names in prompts are acceptable to the hospital.

## Not yet built

Free-text chat with the coordinator; WhatsApp or email delivery of reminders; using MedGemma's tool calling to let it fetch facts itself (kept off on purpose: the engine decides what the model sees).
