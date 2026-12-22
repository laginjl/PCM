# Interface and design system

Status: Implemented for stage 1.

* Navy `#142238`, blue `#438BE8`, white and pale neutral surfaces. Values live in `web/static/app.css`.
* Solid red is used only for a safety breach. Act now is deep amber.
* Every status has an icon and a word. Colour never stands alone.
* Gate, grade and band are one component (`web/templates/_m.html`), so a grade cannot be shown alone.
* Every scored screen carries the provisional notice. Demo data carries the synthetic notice.
* Navigation shows only what the role can use: Decide, Watch, Evidence, Govern.
* Each screen answers one decision. The executive page lists decisions, not KPIs.
* Desktop first from 1366 by 768.

Older research on the first product is in `DESIGN.md`.
