"""Event-ordered shared gateway: views are served in the order they reach the Pi, whichever drone launched first."""

from __future__ import annotations

import heapq
import itertools
from collections import defaultdict
from collections.abc import Generator
from dataclasses import dataclass
from typing import Any

from edge.thermal_model import ORBIT_STEP_S, GatewayQueueSimulator, ServedFrame, SurveyExecution


@dataclass(frozen=True)
class OrbitState:
    """One committed orbit as the ground station knows it."""

    task_key: str
    next_view_s: float  # when its next view reaches the Pi, or reached it if that result is not back yet
    frames_done: int = 0
    dwell_done_s: float = 0.0  # gateway time of the views whose results are back


@dataclass(frozen=True)
class Telemetry:
    """Everything the ground station has heard from the Pi by `now_s`."""

    now_s: float
    temp_c: float
    last_result_s: float
    orbits: tuple[OrbitState, ...]  # in the order their next views reach the Pi


class EventGateway(GatewayQueueSimulator):
    """The shared Pi as a true first-come, first-served queue.

    The conference gateway (`execute_survey`) runs a mission's whole orbit when the drone launches, so nothing that
    happens later can change it. Here `submit` only books the arrival, and `advance` serves the views of all drones
    in time order. One drone alone gets exactly the conference result, because both run the same `survey_steps`.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.now_s = 0.0  # everything up to this time has happened
        self.frames: list[ServedFrame] = []
        self._frames_of: dict[str, list[ServedFrame]] = defaultdict(list)
        self._events: list[tuple[float, int, str, Generator[float, None, SurveyExecution]]] = []
        self._order = itertools.count()  # equal times: first booked, first served
        self._not_arrived: set[str] = set()

    def submit(
        self,
        arrival_s: float,
        task_key: str,
        *,
        views: int | None = None,
        orbit_step_s: float = ORBIT_STEP_S,
    ) -> None:
        """Book the orbit of a launched drone that reaches its target at `arrival_s` (see `survey_steps`)."""
        if arrival_s < self.now_s:
            raise ValueError(f"{task_key} arrives at {arrival_s:.3f} s, but the gateway is at {self.now_s:.3f} s")
        self._not_arrived.add(task_key)
        steps = self.survey_steps(arrival_s, task_key=task_key, views=views, orbit_step_s=orbit_step_s)
        heapq.heappush(self._events, (next(steps), next(self._order), task_key, steps))

    def withdraw(self, task_key: str) -> None:
        """Cancel the booking of a drone that has not arrived yet, because its route changed."""
        if task_key not in self._not_arrived:
            raise ValueError(f"{task_key} has no booking to withdraw, or its drone has already arrived")
        self._not_arrived.remove(task_key)
        self._events = [event for event in self._events if event[2] != task_key]
        heapq.heapify(self._events)

    def advance(self, until_s: float) -> tuple[str, SurveyExecution] | None:
        """Serve views in time order up to `until_s`. Stops at the first orbit that ends and returns its result."""
        while self._events and self._events[0][0] <= until_s:
            self.now_s, _, task_key, steps = heapq.heappop(self._events)
            self._not_arrived.discard(task_key)
            try:
                next_event_s = next(steps)
            except StopIteration as done:
                return task_key, done.value
            heapq.heappush(self._events, (next_event_s, next(self._order), task_key, steps))
        self.now_s = max(self.now_s, until_s)
        return None

    def telemetry(self) -> Telemetry:
        """What the ground station knows at `now_s`.

        The simulation works out a view's end as soon as it reaches the Pi. Until that end has passed, the view shows
        up here only as sent.
        """
        orbits = []
        for next_event_s, order, key, _ in self._events:
            mine = self._frames_of[key]
            back = [f for f in mine if f.end_s <= self.now_s]
            if len(back) < len(mine):
                next_view_s = mine[len(back)].ready_s
            else:
                next_view_s = next_event_s + (self.params.downlink_s if key in self._not_arrived else 0.0)
            dwell_s = sum(f.end_s - f.ready_s + f.downlink_s for f in back)
            orbits.append((next_view_s, order, OrbitState(key, next_view_s, len(back), dwell_s)))
        return Telemetry(
            now_s=self.now_s,
            temp_c=self._temp_at(self.now_s),
            last_result_s=next((f.end_s for f in reversed(self.frames) if f.end_s <= self.now_s), 0.0),
            orbits=tuple(orbit for _, _, orbit in sorted(orbits, key=lambda o: o[:2])),
        )

    def _frames_ahead(self, t_s: float) -> int:
        """Views in service or waiting. (The conference counts drones at their targets instead.)"""
        return sum(1 for _, end_s, _, _ in self._busy_intervals if end_s > t_s)

    def _frame_served(self, frame: ServedFrame) -> None:
        self.frames.append(frame)
        self._frames_of[frame.task_key].append(frame)
