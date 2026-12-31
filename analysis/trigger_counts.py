"""What switched Adaptive-GW views to 320 px in the recorded replay runs. Read-only; prints the counts."""

import csv
from collections import Counter, defaultdict
from pathlib import Path

RUNS = Path(__file__).resolve().parents[1] / "runs/paper"
T_WARN_C = 72.0


def main() -> None:
    for condition in ("live_hil_100_c3_cold", "live_hil_100_c3_hot", "live_hil_100_sealed"):
        causes: Counter[str] = Counter()
        for path in sorted((RUNS / condition).glob("live_hil_cta_adaptive_r*.csv")):
            if path.stem.endswith(("_orbits", "_health")):
                continue
            orbits = defaultdict(list)
            with path.open(newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    orbits[row["survey_idx"]].append(row)
            for views in orbits.values():
                views.sort(key=lambda r: int(r["req_id"]))
                for before, view in zip(views, views[1:], strict=False):
                    if view["imgsz"] == "320":
                        warm, busy = float(before["temp_c"]) >= T_WARN_C, int(before["queue_depth"]) >= 1
                        causes["both" if warm and busy else "temperature" if warm else "queue"] += 1
        print(condition, dict(causes))


if __name__ == "__main__":
    main()
