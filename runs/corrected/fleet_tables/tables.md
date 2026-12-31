# Tables 7 and 8 of the conference paper, corrected

Simulated, 30 seeds. Written by `python -m run.fleet_tables`, whose docstring says how. Published: conference
simulator with its two faults. Corrected: event mode, which has neither. Check: conference gateway with
double-booking blocked. Mean wait in s with 95 % CI and [battery swaps per episode]. p: Wilcoxon test against
SSD with Holm's correction.

## Table 7: dispatchers with identical gateway control

| Workload | Policy | Published | Corrected | Check | p published | p corrected | Wait against SSD |
|---|---|---|---|---|---|---|---|
| light | SSI+ET+GW | 155.4 ± 5.0 [2.33] | 155.4 ± 5.0 [2.33] | 155.4 ± 5.0 | 0.0450 | 0.0450 | holds (higher) |
| light | Ins.+ET+GW | 146.4 ± 5.1 [1.97] | 146.4 ± 5.1 [1.97] | - | 0.0031 | 0.0031 | holds (lower) |
| light | SSD+ET+GW | 150.4 ± 5.6 [1.27] | 150.4 ± 5.6 [1.27] | 150.4 ± 5.6 | - | - | - |
| osm_uniform_burst | SSI+ET+GW | 338.6 ± 20.5 [1.80] | 339.3 ± 20.8 [1.80] | 338.5 ± 20.5 | <1e-6 | 1.0000 | **higher -> no difference** |
| osm_uniform_burst | Ins.+ET+GW | 308.6 ± 25.4 [0.80] | 334.7 ± 19.5 [1.93] | - | 0.0001 | 1.0000 | **higher -> no difference** |
| osm_uniform_burst | SSD+ET+GW | 274.4 ± 21.7 [0.63] | 341.3 ± 21.2 [1.80] | 337.2 ± 20.9 | - | - | - |
| osm_clustered_storm | SSI+ET+GW | 236.3 ± 19.3 [0.40] | 235.2 ± 18.9 [0.37] | 236.3 ± 19.4 | <1e-6 | 1.0000 | **higher -> no difference** |
| osm_clustered_storm | Ins.+ET+GW | 273.4 ± 16.7 [0.43] | 242.2 ± 18.8 [0.40] | - | <1e-6 | 0.2293 | **higher -> no difference** |
| osm_clustered_storm | SSD+ET+GW | 201.7 ± 19.8 [0.10] | 236.5 ± 18.9 [0.40] | 237.0 ± 18.9 | - | - | - |
| osm_tropical_sustained | SSI+ET+GW | 224.0 ± 8.8 [1.17] | 222.7 ± 8.0 [1.13] | 223.4 ± 8.8 | <1e-6 | 1.0000 | **higher -> no difference** |
| osm_tropical_sustained | Ins.+ET+GW | 288.2 ± 13.3 [1.27] | 238.2 ± 10.1 [1.03] | - | <1e-6 | 0.0001 | holds (higher) |
| osm_tropical_sustained | SSD+ET+GW | 155.9 ± 13.1 [0.03] | 222.8 ± 8.7 [0.93] | 223.0 ± 9.6 | - | - | - |

## Table 8: ablation on the sustained tropical load (31 °C surrogate)

Each cell: published -> corrected.

| Configuration | Mean wait (s) | Check (s) | Peak T (°C) | Time >= 80 °C (%) | p | Wait against Full |
|---|---|---|---|---|---|---|
| Full proposed | 155.9 ± 13.1 -> 222.8 ± 8.7 | 223.0 ± 9.6 | 77.0 -> 72.2 | 0.00 -> 0.00 | - -> - | - |
| Without adaptive res. | 182.6 ± 12.2 -> 227.3 ± 9.5 | 226.2 ± 9.6 | 83.6 -> 79.6 | 13.16 -> 3.14 | <1e-6 -> 0.0651 | **higher -> no difference** |
| Without queue trigger | 162.5 ± 12.7 -> 223.5 ± 9.9 | 224.6 ± 9.9 | 78.0 -> 72.8 | 0.08 -> 0.00 | 0.0002 -> 1.0000 | **higher -> no difference** |
| Without thermal trigger | 155.7 ± 12.9 -> 222.8 ± 8.8 | 222.9 ± 9.5 | 79.7 -> 72.9 | 1.62 -> 0.00 | 1.0000 -> 1.0000 | holds (no difference) |
| Without early term. | 179.6 ± 14.5 -> 272.1 ± 9.3 | 274.7 ± 9.6 | 78.7 -> 72.4 | 0.03 -> 0.00 | <1e-6 -> <1e-6 | holds (higher) |
| Without 2T cap | 154.9 ± 12.8 -> 222.4 ± 8.8 | 223.1 ± 9.6 | 78.5 -> 72.3 | 0.64 -> 0.00 | 0.3722 -> 0.0340 | **no difference -> lower** |
| Zero bid weights | 156.6 ± 12.5 -> 222.7 ± 8.0 | 223.4 ± 8.8 | 76.8 -> 72.0 | 0.00 -> 0.00 | 1.0000 -> 1.0000 | holds (no difference) |

## Comparisons in the text of Sections 5.4 and 5.5

Mean wait of A minus B with a paired bootstrap 95 % CI.

| Workload | A | B | Published (s) | Corrected (s) | Corrected (%) | Conclusion |
|---|---|---|---|---|---|---|
| osm_uniform_burst | CTA-ZeroBid | CTA-Dispatch | +3.4 (-1.5 to 8.8) | -2.0 (-7.1 to 3.0) | -0.6 | holds (no difference) |
| osm_uniform_burst | SSI-Auction+EE | SSI-Auction+EE+GW | +0.0 (-1.3 to 1.8) | +0.2 (-1.0 to 1.1) | +0.1 | holds (no difference) |
| osm_uniform_burst | Insertion-640+EE | Insertion+EE+GW | +3.4 (-1.0 to 9.1) | -0.0 (-0.8 to 0.8) | -0.0 | holds (no difference) |
| osm_uniform_burst | CTA-NoAdaptiveRes | CTA-Dispatch | -0.6 (-2.8 to 1.6) | -0.3 (-1.7 to 1.1) | -0.1 | holds (no difference) |
| osm_uniform_burst | SSI-Auction+EE+GW | CTA-ZeroBid | +60.8 (50.4 to 71.9) | +0.0 (0.0 to 0.0) | +0.0 | **higher -> no difference** |
| osm_uniform_burst | Insertion+EE+GW | CTA-ZeroBid | +30.9 (18.2 to 43.9) | -4.6 (-15.7 to 5.3) | -1.3 | **higher -> no difference** |
| osm_clustered_storm | CTA-ZeroBid | CTA-Dispatch | +2.9 (-0.5 to 7.7) | -1.3 (-3.1 to 0.1) | -0.6 | holds (no difference) |
| osm_clustered_storm | SSI-Auction+EE | SSI-Auction+EE+GW | -0.4 (-1.6 to 0.6) | -0.8 (-1.7 to 0.1) | -0.3 | holds (no difference) |
| osm_clustered_storm | Insertion-640+EE | Insertion+EE+GW | +0.8 (-4.6 to 5.8) | -0.4 (-1.4 to 0.5) | -0.2 | holds (no difference) |
| osm_clustered_storm | CTA-NoAdaptiveRes | CTA-Dispatch | +2.3 (-0.3 to 5.1) | -1.2 (-2.6 to 0.1) | -0.5 | holds (no difference) |
| osm_clustered_storm | SSI-Auction+EE+GW | CTA-ZeroBid | +31.6 (22.4 to 42.5) | +0.0 (0.0 to 0.0) | +0.0 | **higher -> no difference** |
| osm_clustered_storm | Insertion+EE+GW | CTA-ZeroBid | +68.7 (54.6 to 83.8) | +7.0 (2.4 to 11.7) | +3.0 | holds (higher) |
| osm_tropical_sustained | CTA-ZeroBid | CTA-Dispatch | +0.7 (-1.5 to 3.0) | -0.1 (-4.1 to 3.8) | -0.1 | holds (no difference) |
| osm_tropical_sustained | SSI-Auction+EE | SSI-Auction+EE+GW | +3.2 (1.6 to 4.7) | +4.3 (2.7 to 6.2) | +2.0 | holds (higher) |
| osm_tropical_sustained | Insertion-640+EE | Insertion+EE+GW | +42.6 (31.4 to 54.2) | +1.7 (-0.3 to 3.7) | +0.7 | **higher -> no difference** |
| osm_tropical_sustained | CTA-NoAdaptiveRes | CTA-Dispatch | +26.7 (22.0 to 31.4) | +4.5 (1.3 to 8.4) | +2.0 | holds (higher) |
| osm_tropical_sustained | SSI-Auction+EE+GW | CTA-ZeroBid | +67.4 (57.2 to 77.4) | -0.0 (-0.0 to 0.0) | -0.0 | **higher -> no difference** |
| osm_tropical_sustained | Insertion+EE+GW | CTA-ZeroBid | +131.6 (120.6 to 142.7) | +15.5 (8.7 to 21.9) | +6.9 | holds (higher) |
| osm_uniform_burst | SSI-Auction+EE+GW | CTA-Dispatch | +64.2 (53.3 to 75.6) | -2.0 (-6.9 to 3.1) | -0.6 | **higher -> no difference** |
| osm_uniform_burst | Insertion+EE+GW | CTA-Dispatch | +34.3 (21.6 to 46.5) | -6.5 (-16.8 to 2.3) | -1.9 | **higher -> no difference** |
| osm_clustered_storm | SSI-Auction+EE+GW | CTA-Dispatch | +34.5 (24.4 to 45.8) | -1.3 (-3.2 to 0.1) | -0.6 | **higher -> no difference** |
| osm_clustered_storm | Insertion+EE+GW | CTA-Dispatch | +71.6 (58.1 to 85.5) | +5.6 (1.2 to 10.0) | +2.4 | holds (higher) |
| osm_tropical_sustained | SSI-Auction+EE+GW | CTA-Dispatch | +68.1 (57.9 to 78.1) | -0.1 (-4.1 to 3.9) | -0.1 | **higher -> no difference** |
| osm_tropical_sustained | Insertion+EE+GW | CTA-Dispatch | +132.3 (120.4 to 144.4) | +15.3 (10.4 to 20.2) | +6.9 | holds (higher) |

## Faults in the published runs

Flights that start while the drone is still on another one, and views the Pi served twice. Policies that are
not listed have neither.

| Workload | Policy | Double-booked flights (%) | Repeated views (%) |
|---|---|---|---|
| osm_tropical_sustained | Insertion-640 | 41.5 | 39.9 |
| osm_tropical_sustained | Insertion-640+EE | 35.6 | 40.6 |
| osm_tropical_sustained | Insertion+EE+GW | 27.8 | 42.2 |
| osm_tropical_sustained | Insertion-320 | 26.0 | 42.7 |
| osm_tropical_sustained | CTA-Dispatch | 62.2 | 0.0 |
| osm_tropical_sustained | CTA-NoAdaptiveRes | 63.6 | 0.0 |
| osm_tropical_sustained | CTA-NoThermalTrig | 62.4 | 0.0 |
| osm_tropical_sustained | CTA-NoQueueTrig | 62.4 | 0.0 |
| osm_tropical_sustained | CTA-NoEarlyExit | 67.9 | 0.0 |
| osm_tropical_sustained | CTA-NoSwapPricing | 62.4 | 0.0 |
| osm_tropical_sustained | CTA-NoQueueStagger | 61.1 | 0.0 |
| osm_tropical_sustained | CTA-No2ThreadCap | 61.9 | 0.0 |
| osm_tropical_sustained | CTA-ZeroBid | 61.3 | 0.0 |
| osm_clustered_storm | Insertion-640 | 16.0 | 35.7 |
| osm_clustered_storm | Insertion-640+EE | 14.7 | 38.2 |
| osm_clustered_storm | Insertion+EE+GW | 12.9 | 38.4 |
| osm_clustered_storm | Insertion-320 | 13.9 | 36.7 |
| osm_clustered_storm | CTA-Dispatch | 44.6 | 0.0 |
| osm_clustered_storm | CTA-NoAdaptiveRes | 43.7 | 0.0 |
| osm_clustered_storm | CTA-NoThermalTrig | 44.6 | 0.0 |
| osm_clustered_storm | CTA-NoQueueTrig | 43.7 | 0.0 |
| osm_clustered_storm | CTA-NoEarlyExit | 51.2 | 0.0 |
| osm_clustered_storm | CTA-NoSwapPricing | 44.2 | 0.0 |
| osm_clustered_storm | CTA-NoQueueStagger | 44.6 | 0.0 |
| osm_clustered_storm | CTA-No2ThreadCap | 44.6 | 0.0 |
| osm_clustered_storm | CTA-ZeroBid | 43.5 | 0.0 |
| osm_uniform_burst | Insertion-640 | 48.2 | 21.3 |
| osm_uniform_burst | Insertion-640+EE | 44.8 | 22.5 |
| osm_uniform_burst | Insertion+EE+GW | 43.4 | 22.4 |
| osm_uniform_burst | Insertion-320 | 47.8 | 21.2 |
| osm_uniform_burst | CTA-Dispatch | 51.8 | 0.0 |
| osm_uniform_burst | CTA-NoAdaptiveRes | 52.3 | 0.0 |
| osm_uniform_burst | CTA-NoThermalTrig | 51.8 | 0.0 |
| osm_uniform_burst | CTA-NoQueueTrig | 52.3 | 0.0 |
| osm_uniform_burst | CTA-NoEarlyExit | 56.8 | 0.0 |
| osm_uniform_burst | CTA-NoSwapPricing | 52.5 | 0.0 |
| osm_uniform_burst | CTA-NoQueueStagger | 51.9 | 0.0 |
| osm_uniform_burst | CTA-No2ThreadCap | 51.8 | 0.0 |
| osm_uniform_burst | CTA-ZeroBid | 52.3 | 0.0 |
