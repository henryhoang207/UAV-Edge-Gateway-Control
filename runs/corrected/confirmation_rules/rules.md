# Section 5.3: simulated confirmation rules, corrected

Simulated, SSD, sustained tropical load, seeds 100-129. Written by `python -m run.confirmation_rules`, whose
docstring says how. Each cell: published -> corrected (event mode).

| Rule | Recall | False-positive rate | F1 | Mean wait (s) |
|---|---|---|---|---|
| any_2 | 0.984 -> 0.984 | 0.369 -> 0.370 | 0.905 -> 0.905 | 155.9 -> 222.8 |
| strong_2 | 0.779 -> 0.828 | 0.125 -> 0.133 | 0.843 -> 0.870 | 155.9 -> 222.8 |
| any_3 | 0.965 -> 0.976 | 0.281 -> 0.282 | 0.915 -> 0.920 | 162.3 -> 240.0 |

Extra wait of any_3 over any_2: +6.4 s published, +17.2 s corrected (13.0 to 21.3, +7.7 %). The paper's sentence **does not hold**.
