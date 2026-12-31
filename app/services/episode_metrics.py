"""Extra episode metrics. The 25 result fields stay in `paper_eval.PaperEpisodeResult`."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class EpisodeMetrics:
    mission_time_mean_s: float  # launch to the end of the last survey, mean over missions
    all_served_s: float  # start of the episode to the end of the last survey
    landings: int  # conference mode: a stop added in flight counts as a new launch, as in its published swaps
    lowest_landing_battery_pct: float | None  # None: no drone landed
    landings_below_reserve: int  # under EnergyConfig.reserve_pct (25 %)
    pi_hot_s: float  # time at 80 C (ThermalParams.t_throttle_c) or hotter


def double_booked_flights(mission_routes: Iterable[Mapping[str, Any]]) -> int:
    """Flights that start while the same drone is still on an earlier one."""
    count, busy_until_s = 0, {}
    for flight in sorted(mission_routes, key=lambda r: r["launched_s"]):
        free_s = busy_until_s.get(flight["drone_id"], 0.0)
        count += flight["launched_s"] < free_s - 1e-3
        busy_until_s[flight["drone_id"]] = max(free_s, flight["finished_s"])
    return count


def diverted_flights(mission_routes: Iterable[Mapping[str, Any]]) -> int:
    """Flights that start in the air after the drone's last survey has ended: it was on its way home."""
    count, survey_end_s = 0, {}
    for flight in sorted(mission_routes, key=lambda r: r["launched_s"]):
        drone_id = flight["drone_id"]
        if drone_id in survey_end_s:
            count += flight["start"]["alt_m"] > 0.1 and flight["launched_s"] > survey_end_s[drone_id] + 1e-2
        survey_end_s[drone_id] = max(survey_end_s.get(drone_id, 0.0), flight["finished_s"])
    return count


def episode_metrics(
    *,
    missions: list[tuple[float, float]],  # (launched, finished) in episode seconds
    landings_pct: list[float],
    reserve_pct: float,
    pi_hot_s: float,
) -> EpisodeMetrics:
    return EpisodeMetrics(
        mission_time_mean_s=round(sum(b - a for a, b in missions) / len(missions), 2) if missions else 0.0,
        all_served_s=round(max((b for _, b in missions), default=0.0), 2),
        landings=len(landings_pct),
        lowest_landing_battery_pct=min(landings_pct, default=None),
        landings_below_reserve=sum(pct < reserve_pct for pct in landings_pct),
        pi_hot_s=round(pi_hot_s, 2),
    )
