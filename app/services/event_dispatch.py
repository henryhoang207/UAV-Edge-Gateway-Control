"""Missions on the event-ordered gateway (`edge.event_gateway`).

In the conference model a mission's gateway time is known the moment it launches. Here a launch only books the drone's
arrival. Until the Pi has served a stop, the mission carries an estimate for it (`edge.dwell_estimate`), renewed before
every decision; then the measured time and views replace it. End time and battery always come from
`sim.energy.estimate`, fed with these per-stop values.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session

from app.models import Mission
from app.services.allocators import Allocator, target_arrival_times_s
from app.services.fleet import DroneState, DroneStatus, get_fleet_state, get_mission_start, record_mission_start
from app.services.flight_planner import extract_route_targets
from app.services.simclock import sim_elapsed_s
from config import MOCK, EnergyConfig, FleetConfig
from edge.dwell_estimate import DwellEstimator
from edge.event_gateway import EventGateway, OrbitState
from edge.thermal_model import SurveyForecast
from sim.energy import haversine_m

if TYPE_CHECKING:
    from app.services.dispatcher import InspectionTask


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


@dataclass
class Stop:
    """One stop of a flying mission. `dwell_s` and `frames` are a forecast until `served`, then what happened."""

    task_id: int
    lat: float
    lon: float
    dwell_s: float = 0.0
    frames: int = MOCK.survey_points
    served: bool = False

    @property
    def key(self) -> str:
        return f"task-{self.task_id}"


@dataclass(frozen=True)
class Decision:
    """One launch, or one stop added in flight, with what was expected of the gateway at that moment."""

    at_s: float
    mission_id: int
    drone_id: str
    task_ids: tuple[int, ...]  # stops still to be served, in route order
    arrival_s: tuple[float, ...]
    dwell_s: tuple[float, ...]
    frames: tuple[int, ...]


class EventFlights:
    """Every launched mission that still has views to be served, booked on one shared gateway.

    The dispatcher gets this in place of the conference gateway object.
    """

    event_ordered = True

    def __init__(
        self,
        gateway: EventGateway,
        estimator: DwellEstimator,
        *,
        sim_origin: datetime,
        energy_cfg: EnergyConfig,
    ) -> None:
        self.gateway = gateway
        self.estimator = estimator
        self.decisions: list[Decision] = []
        self.sim_origin = sim_origin
        self.energy_cfg = energy_cfg
        self.decided_at: datetime | None = None  # last allocation; nothing may launch before it
        self._open: dict[int, list[Stop]] = {}  # mission id -> stops in route order
        self._latest: dict[str, int] = {}  # drone id -> the mission it left on last

    def is_open(self, mission_id: int | None) -> bool:
        """True while the mission's end is unknown because the Pi has not served all its views."""
        return mission_id in self._open

    def is_coming_home(self, drone: DroneState) -> bool:
        """False if `drone`, looked up at an earlier moment, has left again since or still has views to be served."""
        return self._latest.get(drone.drone_id) == drone.last_mission_id and not self.is_open(drone.last_mission_id)

    def forecast_survey(self, arrival_s: float) -> SurveyForecast:
        """Gateway forecast for a candidate arrival (what `CTADispatchAllocator` asks for)."""
        return self.estimator.forecast_survey(arrival_s)

    def launch(self, db: Session, mission: Mission, tasks: list[InspectionTask]) -> None:
        """Book a mission that has just launched, or whose route has just gained `tasks` in flight."""
        self._latest[mission.flight_plan.drone_id] = mission.id
        waiting = [stop for stop in self._open.pop(mission.id, []) if not stop.served]
        if waiting:
            self.gateway.withdraw(waiting[0].key)
        waiting += [Stop(t.task_id, t.lat, t.lon) for t in tasks]
        stops: list[Stop] = []
        for target in extract_route_targets(mission.flight_plan.route):
            stop = min(waiting, key=lambda s: haversine_m((s.lat, s.lon), target))
            waiting.remove(stop)
            stops.append(stop)
        if waiting:
            raise RuntimeError(f"mission {mission.id} has no stop for task(s) {[s.task_id for s in waiting]}")
        self._open[mission.id] = stops
        self._book_next(db, mission)
        assert mission.started_at is not None
        self.refresh(db, mission.started_at)
        self.decisions.append(
            Decision(
                at_s=self.seconds(mission.started_at),
                mission_id=mission.id,
                drone_id=mission.flight_plan.drone_id,
                task_ids=tuple(s.task_id for s in stops),
                arrival_s=tuple(self._arrivals_s(db, mission)),
                dwell_s=tuple(s.dwell_s for s in stops),
                frames=tuple(s.frames for s in stops),
            )
        )

    def advance(self, db: Session, until: datetime) -> bool:
        """Let the Pi serve views up to `until`. True when an orbit ended: event times have changed, so look again."""
        from app.services.dispatcher import record_survey_execution, survey_record  # lazy: it imports this module

        ended = self.gateway.advance(self.seconds(until))
        if ended is None:
            return False
        key, result = ended
        mission_id, stop = next((m, s) for m, stops in self._open.items() for s in stops if s.key == key)
        mission = db.get(Mission, mission_id)
        assert mission is not None
        arrival_s = self._arrivals_s(db, mission)[self._open[mission_id].index(stop)]
        stop.dwell_s, stop.served = result.total_dwell_s, True
        stop.frames = max(1, min(MOCK.survey_points, result.frames_used))
        record_survey_execution(db, stop.task_id, survey_record(stop.task_id, result) | {"arrival_s": arrival_s})
        self._store(db, mission)
        if all(s.served for s in self._open[mission_id]):
            del self._open[mission_id]
        else:
            self._book_next(db, mission)
        return True

    def refresh(self, db: Session, now: datetime) -> None:
        """Before a decision: forecast every stop the Pi has not finished, from what is known at `now` and no more."""
        seen = self.gateway.telemetry()
        if abs(seen.now_s - self.seconds(now)) > 1e-6:
            raise RuntimeError(f"decision at {self.seconds(now):.3f} s, but the gateway is at {seen.now_s:.3f} s")
        flights = []
        for mission_id, stops in self._open.items():
            mission = db.get(Mission, mission_id)
            assert mission is not None
            flights.append((mission, stops, [i for i, stop in enumerate(stops) if not stop.served]))
        # The next stop of each flight is booked already. A later one is planned from the forecast for those before it.
        planned: list[OrbitState] = []
        for depth in range(max((len(waiting) for _, _, waiting in flights), default=1)):
            for mission, stops, waiting in flights:
                if 0 < depth < len(waiting):
                    arrival_s = self._arrivals_s(db, mission)[waiting[depth]]
                    planned.append(
                        OrbitState(stops[waiting[depth]].key, arrival_s + self.estimator.params.downlink_s)
                    )
            self.estimator.update(seen, tuple(planned))
            for _, stops, waiting in flights:
                for i in waiting[: depth + 1]:
                    dwell_s, frames = self.estimator.expected(stops[i].key)
                    stops[i].dwell_s, stops[i].frames = dwell_s, max(1, min(MOCK.survey_points, frames))
        for mission, _, _ in flights:
            self._store(db, mission)

    def seconds(self, at: datetime) -> float:
        return max(0.0, sim_elapsed_s(_utc(self.sim_origin), _utc(at), self.energy_cfg))

    def _arrivals_s(self, db: Session, mission: Mission) -> list[float]:
        """Arrival time at each stop, from the shared flight estimate and the dwell and views of the stops before it."""
        start = get_mission_start(db, mission)
        stops = self._open[mission.id]
        survey = {
            "extra_survey_dwell_s": tuple(s.dwell_s for s in stops),
            "max_survey_waypoints_per_stop": tuple(s.frames for s in stops),
        }
        arrivals = target_arrival_times_s(
            mission.flight_plan.route,
            start_pos=start.pos,
            start_battery_pct=start.battery_pct,
            energy_cfg=self.energy_cfg,
            survey=survey,
        )
        launched_s = self.seconds(mission.started_at)
        return [launched_s + after_launch_s for _, after_launch_s in arrivals]

    def _book_next(self, db: Session, mission: Mission) -> None:
        """Submit the next stop. Its arrival is certain now, because every stop before it has been served."""
        stops = self._open[mission.id]
        i = next(i for i, stop in enumerate(stops) if not stop.served)
        self.gateway.submit(self._arrivals_s(db, mission)[i], stops[i].key)

    def _store(self, db: Session, mission: Mission) -> None:
        stops = self._open[mission.id]
        dwell = tuple(s.dwell_s for s in stops)
        frames = tuple(s.frames for s in stops)
        start = get_mission_start(db, mission)
        record_mission_start(
            db,
            mission,
            replace(
                start,
                extra_survey_dwell_s=round(sum(dwell), 3),
                survey_frames=round(sum(frames) / len(frames)),
                stop_dwell_s=dwell,
                stop_frames=frames,
            ),
        )


def event_tick(
    db: Session,
    t_now: datetime,
    *,
    flights: EventFlights,
    allocator: str | None,
    allocator_obj: Allocator | None,
    fleet_cfg: FleetConfig,
    energy_cfg: EnergyConfig,
) -> list[Mission]:
    """`dispatcher._dispatch_tick` for the event-ordered gateway: the same decision points in the same order.

    The gateway never runs past the next known event. A launch at that event could otherwise reach the Pi in its past.
    """
    from app.services.dispatcher import (  # lazy: the dispatcher imports this module
        _allocate_at,
        _complete_mission_tasks,
        _complete_tasks_of_finished_missions,
        complete_mission_hil_or_sync,
        flying_mission_ends,
        list_pending_tasks,
    )

    dispatched: list[Mission] = []

    def allocate(at: datetime) -> None:
        flights.decided_at = at
        dispatched.extend(
            _allocate_at(
                db,
                at,
                fleet_cfg,
                energy_cfg,
                allocator=allocator,
                allocator_obj=allocator_obj,
                gateway=flights,
                sim_origin=flights.sim_origin,
            )
        )

    _complete_tasks_of_finished_missions(db)
    while True:
        ends = [
            (end, m) for end, m in flying_mission_ends(db, fleet_cfg, energy_cfg) if not flights.is_open(m.id)
        ]
        next_end, finished = min(ends, key=lambda pair: (pair[0], pair[1].id), default=(None, None))
        if next_end is not None and next_end > t_now:
            next_end = finished = None

        freed: list[datetime] = []
        queued = [_utc(t.queued_at) for t in list_pending_tasks(db)]
        if queued and min(queued) <= t_now:
            for drone in get_fleet_state(db, min(queued), fleet_cfg=fleet_cfg, energy_cfg=energy_cfg):
                if (
                    drone.status in (DroneStatus.returning, DroneStatus.swapping)
                    and drone.available_at <= t_now
                    and (next_end is None or drone.available_at < next_end)
                    and (flights.decided_at is None or drone.available_at > flights.decided_at)
                    and flights.is_coming_home(drone)
                ):
                    freed.append(drone.available_at)

        if flights.advance(db, min([t_now, *freed, *([next_end] if next_end is not None else [])])):
            continue
        if freed:
            allocate(min(freed))
        elif next_end is not None and finished is not None:
            complete_mission_hil_or_sync(db, finished, next_end, use_hil=False)
            _complete_mission_tasks(db, finished)
            allocate(next_end)
        else:
            allocate(t_now)
            break
    db.commit()
    return dispatched
