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
