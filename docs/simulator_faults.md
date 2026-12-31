# Two faults in the first fleet simulator

The first version of the fleet simulator had two faults. An early draft of the paper reported its results (a waiting-time reduction of 11-46 % for
SSD). Those results are **withdrawn**. The paper uses the corrected ones.

1. **One drone could fly two missions at once.** The dispatcher looked back at past times, where a drone that was still busy appeared to be flying
   home. Policies that divert returning drones (SSD and Insertion) then launched it again. This affected 45-62 % of SSD's flights in the three busy
   workloads, and none of SSI's.
2. **Insertion served some stops twice.** When a stop was added in flight, the remaining stops were served again.

Not affected: FIFO, SSI, light traffic, and everything measured on the Raspberry Pi.

## What to use

| Gateway mode | Faults | Used for |
|---|---|---|
| `gateway_mode="event"` | None | All fleet results in the paper, saved in `runs/corrected/` |
| Default ("conference" mode in the code) | Both | Only to show the effect of the faults, and as a regression test |
| Default with `block_double_booking=True` | Only the second | A cross-check |

`runs/paper/main_results.csv`, `summary_table.*`, `param_sensitivity.csv`, `rho_sensitivity.csv`, `scale_out_results.csv`,
`downlink_sensitivity.csv`, `fault_resilience.csv`, `confirmation_rules.csv` and `trace_snapshot.json` come from the first version. The scripts call them
"published". They are kept so that anyone can check the correction; do not cite them.

## Effect (mean wait, SSD minus SSI, 30 seeds)

| Workload | With the faults | Corrected |
|---|---|---|
| Light | -5.0 s | -5.0 s |
| Uniform burst | -64.2 s | +2.0 s |
| Clustered storm | -34.5 s | +1.4 s |
| Sustained tropical | -68.1 s | +0.1 s |

Run `python -m run.double_booking --summary` and `python -m run.fleet_tables --summary` to rebuild these comparisons from the saved episodes.
