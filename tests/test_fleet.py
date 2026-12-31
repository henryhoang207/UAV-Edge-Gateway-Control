from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base
from app.models import FlightPlan, Mission, MissionState, PlanStatus, Report, ReportStatus
from app.services.fleet import (
    DroneStatus,
    MissionStart,
    get_drone_state,
    get_mission_start,
    record_mission_start,
    select_drone_for_target,
    set_drone_offline,
)
from app.services.flight_planner import FlightPlanner
from config import ENERGY, FLEET
from sim.energy import estimate

MONITOR_HEADERS = {"X-Role": "monitor"}  # control endpoints need the monitor role
_MEDIA = Path(__file__).resolve().parents[1] / "mock" / "media"


@pytest.fixture()
def db_session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'fleet_test.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with local() as db:
        yield db


def _make_mission(
    db: Session,
    *,
    lat: float,
    lon: float,
    drone_id: str,
    start_battery_pct: float = 100.0,
    started_at: datetime | None = None,
    return_to_home: bool = True,
) -> tuple[Mission, float, float]:
    report = Report(lat=lat, lon=lon, photo_path="seed/pothole-1.jpg", status=ReportStatus.uav_dispatched)
    db.add(report)
    db.flush()

    proposal = FlightPlanner().propose(
        lat,
        lon,
        drone_id=drone_id,
        start_pos=(FLEET.base_lat, FLEET.base_lon, FLEET.base_alt_m),
        start_battery_pct=start_battery_pct,
        return_to_home=return_to_home,
    )
    plan = FlightPlan(
        report_id=report.id,
        drone_id=proposal.drone_id,
        altitude_m=proposal.altitude_m,
        survey_radius_m=proposal.survey_radius_m,
        route=proposal.route,
        status=PlanStatus.approved,
    )
    db.add(plan)
    db.flush()

    mission = Mission(
        flight_plan_id=plan.id,
        report_id=report.id,
        state=MissionState.takeoff if started_at else MissionState.pending,
        started_at=started_at,
    )
    db.add(mission)
    db.flush()

    est = estimate(
        plan.route,
        start_battery_pct=start_battery_pct,
        start_pos=(FLEET.base_lat, FLEET.base_lon, FLEET.base_alt_m),
    )
    if started_at is not None:
        record_mission_start(
            db,
            mission,
            MissionStart(FLEET.base_lat, FLEET.base_lon, FLEET.base_alt_m, start_battery_pct),
        )
    db.commit()
    db.refresh(mission)
    return mission, est.duration_s, est.end_battery_pct


def test_fleet_config_has_three_drones_and_2km_radius():
    assert len(FLEET.drone_ids) == 3
    assert FLEET.service_radius_m == 2000.0








def test_battery_swap_below_threshold_takes_swap_duration_then_resets_to_100(db_session: Session):
    t0 = datetime(2026, 11, 16, 10, 0, tzinfo=UTC)
    m1, dur1, end_bat1 = _make_mission(
        db_session,
        lat=10.7880,
        lon=106.7120,
        drone_id="sim-uav-2",
        start_battery_pct=70.0,
        started_at=t0,
    )
    assert end_bat1 < ENERGY.swap_below_pct
    landed_at = t0 + timedelta(seconds=dur1)

    swapping = get_drone_state(db_session, "sim-uav-2", landed_at + timedelta(seconds=10.0))
    assert swapping.status == DroneStatus.swapping
    assert swapping.battery_pct == end_bat1
    assert swapping.available_sim_s == pytest.approx(ENERGY.swap_duration_s - 10.0)

    after_swap = get_drone_state(
        db_session,
        "sim-uav-2",
        landed_at + timedelta(seconds=ENERGY.swap_duration_s + 5.0),
    )
    assert after_swap.status == DroneStatus.idle
    assert after_swap.battery_pct == ENERGY.full_battery_pct
    assert after_swap.available_sim_s == 0.0

    m2, _, _ = _make_mission(
        db_session,
        lat=10.7800,
        lon=106.7030,
        drone_id="sim-uav-2",
        start_battery_pct=after_swap.battery_pct,
        started_at=landed_at + timedelta(seconds=ENERGY.swap_duration_s + 5.0),
    )
    assert get_mission_start(db_session, m2).battery_pct == 100.0
    assert m1.id != m2.id


def test_returning_and_offline_statuses(db_session: Session):
    t0 = datetime(2026, 11, 16, 10, 0, tzinfo=UTC)
    _, dur1, _ = _make_mission(
        db_session,
        lat=10.7820,
        lon=106.7050,
        drone_id="sim-uav-2",
        start_battery_pct=100.0,
        started_at=t0,
        return_to_home=False,
    )

    returning = get_drone_state(db_session, "sim-uav-2", t0 + timedelta(seconds=dur1 + 5.0))
    assert returning.status == DroneStatus.returning
    assert returning.altitude_m > 0.0
    assert (returning.lat, returning.lon) != (FLEET.base_lat, FLEET.base_lon)

    back_home = get_drone_state(db_session, "sim-uav-2", t0 + timedelta(seconds=dur1 + 500.0))
    assert back_home.status == DroneStatus.idle
    assert back_home.altitude_m == 0.0

    set_drone_offline(db_session, "sim-uav-1", True)
    set_drone_offline(db_session, "sim-uav-3", True)
    assert get_drone_state(db_session, "sim-uav-3", back_home.available_at).status == DroneStatus.offline

    chosen = select_drone_for_target(db_session, 10.7800, 106.7030, now=t0 + timedelta(seconds=dur1 + 500.0))
    assert chosen is not None
    assert chosen.drone_id == "sim-uav-2"


def test_drone_ids_and_base_have_a_single_source():
    from config import UAV

    assert UAV.drone_ids == FLEET.drone_ids
    assert (UAV.home_lat, UAV.home_lon) == (FLEET.base_lat, FLEET.base_lon)


_FLEET_KEYS = {"district", "base", "weather", "drones", "queue", "decisions"}
_DRONE_KEYS = {
    "drone_id",
    "status",
    "battery_pct",
    "position",
    "heading_deg",
    "mission_id",
    "report_id",
    "target",
    "available_at",
    "last_decision",
}


def _post_report(client, lat: str, lon: str) -> dict:
    with (_MEDIA / "pothole-1.jpg").open("rb") as photo:
        res = client.post(
            "/reports", data={"lat": lat, "lon": lon}, files={"photo": ("pothole-1.jpg", photo, "image/jpeg")}
        )
    assert res.status_code == 201
    return res.json()
