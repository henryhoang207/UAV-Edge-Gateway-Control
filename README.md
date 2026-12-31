# Thermal- and Queue-Aware Edge-Gateway Control for Multi-UAV Road Inspection

Code and logs for the paper by Hoan Huu Hoang, Chi Mai Le, Hai Minh Tran, Huy-Thong Nguyen Hong and Tho Duc Mai (submission to CITA 2027).

Several drones share one Raspberry Pi 3 that detects road damage in their images. A controller picks the image size and the number of CPU threads
from the Pi's temperature and queue, and ends an orbit after two strong detections. The Pi results are **measured**. The drones and the fleet results are
**simulated**.

## Set up

Python 3.11 or 3.12.

```
python -m venv .venv
.venv/Scripts/activate        # Linux and macOS: source .venv/bin/activate
pip install -r requirements.txt
python -m run.check --quick   # lint, simulator tests, 8 saved episodes
```

## Reproduce the paper

All commands run from the repo root. "Rebuild" uses the saved logs and takes seconds. "Rerun" simulates again.

| Paper | Evidence | Rebuild from saved logs | Rerun |
|---|---|---|---|
| Table 2 (Pi profiling) | Measured | `runs/pi_logs/` (raw logs) | `scripts/pi_run_*.sh` on a Pi |
| Table 3 (accuracy) | Measured | `runs/paper/vision_eval_summary.json` (saved result) | `python -m run.eval_edge_accuracy` (needs weights and test images) |
| Tables 4 and 5 (replay on the Pi) | Measured | `python analysis/analyze_hil.py` | `python -m run.live_hil_experiment` (needs a Pi, weights and images) |
| Table 6, ablations in Section 5.5 | Simulated | `python -m run.fleet_tables --summary` | `python -m run.fleet_tables --workers 8` |
| Confirmation rules in Section 5.3 | Simulated | `python -m run.confirmation_rules --summary` | `python -m run.confirmation_rules --workers 8` |
| Sensitivity in Section 5.5, trace of Fig. 4 | Simulated | `python -m run.secondary_checks --summary` | `python -m run.secondary_checks --workers 8` |
| Figs. 2, 3 and 4 | Both | `python figures/make_figures.py` | |
| Fig. 1 | Drawing | `python figures/make_fig1.py` (needs weights and images) | |

Reruns first repeat the withdrawn episodes and stop if any field differs, so use Python 3.12 for them: 3.11 rounds the last digit of one field differently.

### Names

| In the code and logs | In the paper |
|---|---|
| `CTA-Dispatch`, `cta` | SSD+ET+GW |
| `EE`, `early_exit` | Early termination (ET) |
| `cta_adaptive` | Adaptive-GW |
| `early_exit_640`, `static_640` | ET-640, Static-640 |
| `osm_tropical_sustained`, `osm_uniform_burst`, `osm_clustered_storm` | Sustained tropical, uniform burst, clustered storm |
| `any_2`, `conf_0.40`, `strong_2` | The three rules of Table 5 |
| `published`, "conference" | The first simulator version, withdrawn |

## Layout

| Path | Contents |
|---|---|
| `edge/` | Pi worker with the controller (`worker.py`), profiler, heat and queue models |
| `app/services/`, `sim/` | Dispatchers, flight, battery and map models, episode runner (`paper_eval.py`) |
| `run/` | Entry points |
| `analysis/`, `figures/` | Replay analysis and figure scripts |
| `runs/pi_logs/`, `runs/paper/live_hil_*` | Raw measurements from the Pi, in a room at about 25 °C |
| `runs/corrected/` | Fleet results used in the paper |
