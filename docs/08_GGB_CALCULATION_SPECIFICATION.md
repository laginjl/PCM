# Gate Grade Band calculation specification

Status: Implemented and Tested. All constants are Provisional. The band is Pending review by a healthcare statistician (Article 18).

Code: `precisiongate/domain`. Constants: `domain/frame.py`, frame `GGB-2.0-P1`.

## 1. Attainment of one KPI (Article 15)

`a = clamp((value - floor) / (target - floor), 0, 1)`. The same formula serves indicators where lower is better.

State: below floor, between, or at or beyond target.

## 2. Pillar attainment (Article 17, first rule)

Weighted mean of the attainments of the KPIs that were received, are applicable and have enough volume. Items in the unscored basket never enter.

## 3. Grade (Article 17, rules two to four)

`A = product over pillars of max(x, 0.05) ^ w`, where weights are positive and add to 1. A pillar approved as not applicable gives its weight to the others in proportion.

| Condition | Cap |
|---|---|
| Safety below 0.60 or Clinical below 0.50 | 69 |
| Any other pillar below 0.40 | 84 |

The lowest cap wins. Verdicts: On track from 85, Watch from 70, Act now below 70.

## 4. Gate (Article 8)

Breach when a ratified Critical Requirement has failed, open when a critical event is inside its 24 hour and 7 day limits, clear otherwise. Counts add up the tree.

## 5. Band (Article 18)

1. Interval of the measured value: Wilson 90% for a rate, exact Poisson for a count, order statistics for a median. A single figure has no interval.
2. Widen by 0.10 for tier 3 and 0.20 for tier 4, on each side.
3. Due and not received enters at 0 and at 1.
4. Compute the grade, with its caps, at all lower and all upper values.
5. Roll up with the same two passes.

Below 80% completeness the result reads Not reliable.

## 6. Rolling up (Article 20)

For each pillar, the parent is the mean of its children weighted by activity times adjustment (0.5 to 2). The grade is computed from those pillars with the parent's weights. A second result with every adjustment at 1 is stored beside it.

## 7. Order

* Standing: units without a breach first, then grade. Open equals clear.
* Attention: breach, open, then lowest grade.
* A difference inside both bands is not meaningful.
* Each comparison states whether its order holds when each weight moves by a quarter.

## 8. Properties proved by generated tests

Monotonic, dominance, no grade buys back a breach, gate first order, floor rule, grade inside band, roll up limits, rebuild from storage.
