from pathlib import Path

import pytest

from app.csvio import read_bookings, read_technicians
from app.engine.history import learn
from app.engine.optimise import Action, apply, best_slot, cp_sat_replan, eligible, full_replan, recommend
from app.engine.simulate import World, forecast, objective

DATA = Path(__file__).resolve().parents[1] / "data" / "sample"


@pytest.fixture(scope="module")
def learned():
    return learn(DATA / "history")


@pytest.fixture()
def world(learned):
    techs = read_technicians((DATA / "technicians.csv").read_text())
    jobs, assigned = read_bookings((DATA / "bookings.csv").read_text(), {t.id for t in techs})
    plan = {t.id: [] for t in techs}
    for j in jobs:
        plan[assigned[j.id]].append(j.id)
    return World(clock=8.0, techs={t.id: t for t in techs}, jobs={j.id: j for j in jobs}, plan=plan, learned=learned)


def test_learning_recovers_hidden_behaviour(learned):
    assert learned.tech_type("meena", "brake")["mean"] > 1.25  # Meena is slow on brakes
    assert learned.tech_type("arjun", "trans")["mean"] < 0.9   # Arjun is a transmission specialist
    assert learned.supplier("QuickSpares")["on_time"] < learned.supplier("OEM Central")["on_time"]
    assert learned.no_show_early > learned.no_show_later


def test_forecast_shapes(world):
    f = forecast(world, n=500)
    assert set(f["jobs"]) == set(world.jobs)
    for j in f["jobs"].values():
        assert 0 <= j["p_late"] <= 1
        assert j["plan_end"] > j["plan_start"]
    # the Creta waits on unreliable QuickSpares pads and Meena is slow on brakes
    assert f["jobs"]["ro-51004"]["p_late"] > 0.3


def test_common_random_numbers_make_forecasts_repeatable(world):
    assert forecast(world, n=300) == forecast(world, n=300)


def test_sister_store_transfer_reduces_creta_risk(world):
    before = objective(world)["late_by"]["ro-51004"]
    after = objective(apply(world, Action("transfer", "ro-51004")))["late_by"]["ro-51004"]
    assert after < before


def test_recommendations_never_hurt_the_moved_job(world):
    for r in recommend(world):
        assert r["gain"] > 0
        assert r["risk_after"] <= r["risk_before"] + 0.02


def test_ev_jobs_stay_with_ev_technicians(world):
    new = cp_sat_replan(world, time_limit=2)
    assert new is not None
    tech = new.tech_of("ro-51001")
    assert new.techs[tech].ev_certified


def test_full_replan_improves_the_day(world):
    before = objective(world)["score"]
    new, changes, info = full_replan(world)
    assert objective(new)["score"] < before
    assert sorted(j for q in new.plan.values() for j in q) == sorted(world.jobs)


def test_a_car_moved_by_hand_takes_the_place_that_does_least_harm(world):
    """Moving a car used to put it first in the new bay's queue, ahead of earlier bookings."""
    moves = [(j, t) for t in world.plan for j in world.jobs if world.tech_of(j) != t and eligible(world, j, t)]
    assert len(moves) > 30
    later = 0
    for job, tech in moves:
        cost = [objective(apply(world, Action("move", job, world.tech_of(job), tech, p)))["score"]
                for p in range(len(world.plan[tech]) + 1)]
        slot = best_slot(world, job, tech)
        assert cost[slot] <= min(cost) + 0.001
        later += slot > 0
    assert later > len(moves) / 2, "most cars belong behind a booking that is already there"


def test_a_moved_car_never_goes_ahead_of_one_being_worked_on(world):
    first = world.plan["divya"][0]
    world.jobs[first].status, world.jobs[first].fixed_start = "in_progress", 8.0
    assert best_slot(world, "ro-51004", "divya") >= 1
