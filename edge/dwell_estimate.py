"""The expected queue wait, processing time and chip temperature that the dispatch score, Eq. (3), uses.

The estimate is built from what has come back from the Pi so far (`Telemetry`) and the orbits already committed to.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from functools import partial
from typing import Any

from edge.event_gateway import EventGateway, OrbitState, Telemetry
from edge.thermal_model import SurveyForecast, ThermalParams, VisionCalibration


class DwellEstimator:
    """RC heat model and first-come, first-served queue, run forward from the latest telemetry.

    Every committed orbit is played out with its expected number of views. A candidate orbit is then forecast with the
    conference formula (`GatewayQueueSimulator.forecast_survey`) on top of that expected load.
    """

    def __init__(self, params: ThermalParams, vision: VisionCalibration, **control: Any) -> None:
        self.params = params
        self._new_model: Callable[..., EventGateway] = partial(EventGateway, params=params, vision=vision, **control)
        self.update(Telemetry(0.0, params.steady_temp_c("idle"), 0.0, ()))

    def update(self, seen: Telemetry, planned: tuple[OrbitState, ...] = ()) -> None:
        """Start again from `seen`. `planned` are committed orbits the Pi has not been told about yet."""
        orbits = sorted((*seen.orbits, *planned), key=lambda o: o.next_view_s)
        # If a view is in service, start the model when that service started. The temperature then is taken as the
        # one measured now: the difference is below 0.3 C.
        in_service = orbits and orbits[0].next_view_s <= seen.now_s
        self._start_s = max(orbits[0].next_view_s, seen.last_result_s) if in_service else seen.now_s

        self._model = model = self._new_model(initial_temp_c=seen.temp_c)
        model.now_s = -math.inf  # orbits already under way arrived before the model starts
        for orbit in orbits:
            first_view_s = max(0.0, orbit.next_view_s - self._start_s)
            model.submit(first_view_s - self.params.downlink_s, orbit.task_key, views=self._views_left(orbit))

        self._expected: dict[str, tuple[float, int]] = {}
        by_key = {orbit.task_key: orbit for orbit in orbits}
        windows = []
        while (ended := model.advance(math.inf)) is not None:
            key, rest = ended
            orbit = by_key[key]
            waited_s = max(0.0, self._start_s - orbit.next_view_s)
            self._expected[key] = (
                round(orbit.dwell_done_s + waited_s + rest.total_dwell_s, 3),
                orbit.frames_done + rest.frames_used,
            )
            windows.append((max(0.0, rest.arrival_s), rest.finish_s, key))
        for start_s, end_s, key in windows:  # after the run, so that they only affect candidate forecasts
            model.register_projected_window(start_s, end_s, task_key=key)

    def expected(self, task_key: str) -> tuple[float, int]:
        """Total gateway time and views expected for a committed orbit, including what has already happened."""
        return self._expected[task_key]

    def forecast_survey(self, arrival_s: float) -> SurveyForecast:
        """Forecast for a candidate orbit whose drone would arrive at `arrival_s`."""
        return self._model.forecast_survey(arrival_s - self._start_s)

    def _views_left(self, orbit: OrbitState) -> int:
        cfg = self._model.policy.cfg
        expected = self._model.expected_frames(self._model.fixed_imgsz or cfg.default_imgsz, cfg.max_survey_frames)
        if orbit.frames_done >= expected:  # no early exit by now: most likely a clean road, which takes every view
            expected = cfg.max_survey_frames
        return max(1, round(expected) - orbit.frames_done)
