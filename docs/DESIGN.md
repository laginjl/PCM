# Command view: design principles and sources

The command view is the screen a group CEO, hospital director or HOD opens first. It follows a few
well-tested rules. Each rule below names its source; where a choice is our own judgement, it says so.

| Rule | How the view applies it | Source |
|------|-------------------------|--------|
| Overview first, zoom and filter, then details on demand | One big score for the scope, then every hospital at once (dot strip and tiles), then a hospital, a department, and finally a KPI panel that slides in | Shneiderman's information-seeking mantra (1996); see [Recorded Future's summary](https://www.recordedfuture.com/blog/information-seeking-mantra) |
| Compare lengths, not angles | Bars, bullet graphs and a 0–100 meter. No dials or speedometers | Cleveland (1985), via [Tableau: bullet graphs beat gauge charts](https://www.tableau.com/blog/bullet-graphs-beat-gauge-charts); Stephen Few, *Information Dashboard Design* |
| Animate to explain change, briefly | Numbers count up, bars grow, dots slide into place, views cross-fade (under 0.8 s). All motion is off for people who ask their system to reduce it | Heer & Robertson, [Animated Transitions in Statistical Data Graphics](https://idl.uw.edu/papers/animated-transitions) (2007) |
| Few alerts, and each one fixable | "Needs attention" shows at most seven items. Breaches are never hidden, but beyond three they are summarised. A red flag clears only when its cause is fixed | Hospital dashboards lose users when flags "would just always be red" and feel unfixable: [PMC6962088](https://pmc.ncbi.nlm.nih.gov/articles/PMC6962088) |
| Fast | One feed per scope, cached, about 0.5 s for 120 hospitals | Same study: slow loading caused usability problems |
| Status never by colour alone | Every tier and gate has an icon and a word as well as a colour | WCAG 2.2 1.4.1 (Use of Color) |
| Show uncertainty | Each grade has a "likely between" range; unreliable grades are labelled | PCM v2.0 proposal |
| Rank by need, not by score alone | Default order: overdue critical events first, then lowest grade | PCM v2.0 proposal |

Colours: green, amber and red mean status only. Magnitude (pillar bars, KPI bars) is always one blue,
so colour never means two things. Works in light and dark mode, and down to phone width.

Our own judgement, to test in the pilot: the tier cut-offs (85 / 70), the tile layout for chains
of 100+ hospitals, and which attention rules matter most to real directors.

## Refinement, Dec 2026 (founder brief)

- **Palette:** deep navy #142238, secondary navy #263A55, canvas #F3F6FA, data blue #438BE8, healthy #24966B, watch #D69A32, critical #D94C53, muted #AAB5C4, white. Muted #AAB5C4 is used for axes, gridlines and dark-mode text only: on white it fails WCAG contrast, so light-mode body text uses a darker slate (#5B6B80). Status colours have darker "ink" variants for text.
- **Colour is semantic.** Blue = ordinary data. Green / amber / deep amber = performance tier (On track / Watch / Act now). **Solid red is reserved for a safety breach** (critical event overdue) and appears only as a solid badge or banner with a shield icon. A low grade never uses that red, so a poor grade and a safety breach can never be confused.
- **Network view:** ranked dot plot (rank, grade dot, last-month ring, likely band, change, safety gate, data reliability), sortable by column; the beeswarm distribution stays as a secondary overview. Tiles remain as an alternative.
- **Pillars:** bars plus last-month ring, target tick (85) and change.
- **KPI evidence:** weekly XmR control chart (Wheeler/NHS "Making Data Count"): limits = mean ± 2.66 × average moving range, needs ≥ 12 complete weeks; signals = point beyond a limit, 7 in a row on one side of the mean, 6 rising/falling in a row. Shows target, safe limit, sample size, a plain-words verdict (improving / deteriorating / normal variation) and whether the process can meet its target.
- **Themes:** group command centre dark by default; hospital, department and KPI evidence light; user can force dark or light.
- **Phone:** its own layout (back link instead of breadcrumbs, attention first, ranked rows become cards, KPI evidence becomes a bottom sheet).
- **Logo:** `pcm/static/brand/` (built by `tools/make_logo.py`, text outlined from Inter SemiBold): navy shield with a gate notch and a blue dot; horizontal, white-on-navy, symbol, app icon, favicon.
