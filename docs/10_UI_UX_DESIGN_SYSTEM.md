# Interface and design system

Status: Implemented, second version, 2026-12-23. Rule: simple outside, sophisticated inside.

## Menu

| Menu | Holds |
|---|---|
| Overview | A home for each role. Staff see Today, Incidents and Figures instead |
| Performance | Results from group to indicator, Compare |
| Attention | To act on, Critical events, Decisions |
| Actions | CARE |
| Evidence | Figures, indicator registry, audit history |
| Administration | Setup, units, indicators, licences, people, rules, system |

The order follows a working day: how are we doing, what needs me, what is being fixed, what is the proof, how is it set up. `web/core.py` holds the menu and shows only what a role can use. The server checks every action again in `services/access.py`.

## Rules for a screen

* One purpose, one main action, the answer in the first view.
* Method, weights, limits and history sit in closed sections below. They are never removed.
* Uncertainty is never closed away: the band, its provisional label and missing figures stay beside the headline grade.
* Gate, grade and band are one component (`templates/_m.html`), so a grade cannot be shown alone.
* Plain words first. PCM terms appear where the method is explained.

## Look

* Navy `#142238`, blue `#438BE8`, white and cool greys. Values live in `web/static/app.css`. Typeface Inter, served by the application.
* Solid red only for a safety breach. Act now is deep amber. Green is a confirmed good state.
* Every status has an icon and a word.
* Desktop first from 1366 by 768, tested from 360 to 1920 pixels. `/` moves to search, Escape closes the account menu.

Older research on the first product is in `DESIGN.md`.
