# Section 5.5: the 10-seed checks, corrected

Simulated, seeds 100-109. Written by `python -m run.secondary_checks`, whose docstring says how. Corrected:
event mode; for the fault runs the conference gateway with double-booking blocked. Mean wait with 95 %
intervals.

| Check | Published | Corrected | The paper's statement |
|---|---|---|---|
| SSD's recall with view correlation 0.613 / 0.851 (storm) | 0.984 / 0.961 | 0.984 / 0.955 | holds |
| Zero against default weights, and halved or doubled ones (tropical) | 179.7 against 180.4 s, -0.7 (-3.7 to 2.2); largest other shift -1.4 s (w_q=2.0) | 209.1 against 209.6 s, -0.5 (-1.9 to 0.8); largest other shift +2.5 s (w_q=2.0) | **does not hold** |
| 10 drones: SSD / SSI / Insertion (tropical) | 153.6 / 163.6 / 202.8 s; SSD minus SSI -10.0 (-19.4 to -1.6), minus Insertion -49.2 (-56.6 to -41.5) | 163.0 / 163.8 / 177.0 s; SSD minus SSI -0.8 (-6.0 to 3.7), minus Insertion -14.0 (-19.5 to -8.5) | **does not hold** |
| SSD with 100 instead of 20 ms of downlink (storm) | +0.1 s | +1.0 s | **does not hold** |
| Tasks served in the 90 fault runs (storm) | 1575 of 1575 tasks | 1575 of 1575 tasks | holds |

## Fig. 4: gateway trace, tropical load, seed 100

| Policy | Peak (°C) | Views at 80 °C or more | Longest queue wait of a view (s) |
|---|---|---|---|
| Insertion-640 | 83.3 | 39 of 329 | 3.1 |
| Insertion-640+EE | 78.6 | 0 of 204 | 2.9 |
| Insertion+EE+GW | 72.4 | 0 of 213 | 1.0 |
| CTA-Dispatch | 72.0 | 0 of 214 | 1.0 |
