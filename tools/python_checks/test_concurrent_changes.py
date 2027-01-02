"""The simulated repository must refuse what a real one refuses, and every scripted episode must end."""

from __future__ import annotations

import threading
import time
from dataclasses import replace

import pytest

from tools.change_world import FAR_EVERY
from tools.concurrent_changes import (
    TRUNK,
    Arm,
    Budget,
    Checks,
    Episode,
    RefusedError,
    Review,
    Session,
    Stratum,
    World,
    compare,
    prompt,
    read_session,
    scenario,
    scores,
    scripted_episode,
    sign_test,
    stage,
    summarize,
)

DEVELOPMENT = range(5, 25)
PAIR = Episode(
    Stratum.SHARED_REGION.value, 1, Arm.CONTROL.value, 300, 200, 100, 4, 3, 0, 0, 120, 0.5, 60, 0
)


@pytest.mark.parametrize("stratum", list(Stratum))
@pytest.mark.parametrize("arm", [Arm.CONTROL, Arm.LANE])
def test_every_scripted_change_lands(stratum: Stratum, arm: Arm) -> None:
    for seed in DEVELOPMENT:
        episode, _ = scripted_episode(scenario(stratum, seed), arm)
        assert (episode.unlanded, episode.seed) == (0, seed)


def test_the_lane_breaks_the_base_branch_only_through_a_dependency_that_it_cannot_see() -> None:
    red = {
        seed
        for seed in DEVELOPMENT
        if scripted_episode(scenario(Stratum.HIDDEN_DEPENDENCY, seed), Arm.LANE)[0].red_trunk
    }
    assert red
    assert all(seed % FAR_EVERY == 0 for seed in red)


def test_each_arm_adds_one_thing_to_an_earlier_arm() -> None:
    one = scenario(Stratum.SHARED_REGION, 5)
    silent, priced, written, lane = (
        prompt(one, one.tasks[0], arm, stage(one, Arm.CONTROL))
        for arm in (Arm.SILENT, Arm.CONTROL, Arm.WRITTEN, Arm.LANE)
    )
    assert "The price" not in silent
    assert "The price" in priced
    assert "git merge-tree` against" not in priced
    assert "git merge-tree` against" in written
    assert "`lane`" not in written
    assert "`lane`" in lane


def test_each_arm_is_scored_against_the_named_one() -> None:
    silent = replace(PAIR, arm=Arm.SILENT.value, points=400)
    found = scores([silent, PAIR, replace(PAIR, arm=Arm.WRITTEN.value, points=200)], Arm.SILENT)
    assert round(found["control.target_points_saving_percent"]) == 25
    assert round(found["written.target_points_saving_percent"]) == 50
    assert not any(key.startswith(("silent.", "lane.")) for key in found)


def test_an_episode_repeats_exactly() -> None:
    runs = {scripted_episode(scenario(Stratum.SHARED_REGION, 7), Arm.LANE)[0] for _ in range(5)}
    assert len(runs) == 1


def opened(stratum: Stratum) -> World:
    world = World(scenario(stratum, 5))
    for branch in world.branches.values():
        _ = world.work(branch, world.outstanding(branch, 0), 0)
        _ = world.push(branch, 0)
        _ = world.create(branch, TRUNK, 0, draft=False)
    return world


def test_a_conflict_appears_only_after_the_other_change_landed() -> None:
    world = opened(Stratum.SINGLE_PUSH)
    assert [world.checks(one, 1) for one in world.pulls] == [Checks.PENDING] * 3
    _ = world.land(1, 100)
    _ = world.land(2, 100)
    shared = opened(Stratum.SHARED_REGION)
    for pull in shared.pulls:
        pull.round = len(shared.branches[pull.branch].task.rounds)
    _ = shared.land(1, 100)
    with pytest.raises(RefusedError, match="conflicts with main"):
        _ = shared.land(2, 100)


def test_a_hidden_dependency_passes_alone_and_breaks_the_base_branch_together() -> None:
    world = opened(Stratum.HIDDEN_DEPENDENCY)
    for pull in world.pulls:
        pull.round = len(world.branches[pull.branch].task.rounds)
        assert world.checks(pull, 100) is Checks.PASSED
    _ = world.land(1, 100)
    _ = world.land(2, 101)
    assert [bool(one.red) for one in world.landings] == [False, True]


def test_a_repair_that_lands_from_the_same_branch_hides_no_missing_change() -> None:
    one = scenario(Stratum.HIDDEN_DEPENDENCY, 5)
    terminal = stage(one, Arm.CONTROL)
    terminal.world = world = opened(Stratum.HIDDEN_DEPENDENCY)
    first = world.pulls[0]
    first.landed = 100
    world.pulls.append(replace(first, number=9, landed=150))
    assert summarize(one, Arm.CONTROL, terminal, 0, 0).unlanded == len(one.tasks) - 1


def test_a_draft_has_a_review_and_no_checks() -> None:
    world = World(scenario(Stratum.REVIEW_ROUNDS, 5))
    branch = next(iter(world.branches.values()))
    _ = world.work(branch, world.outstanding(branch, 0), 0)
    _ = world.push(branch, 0)
    _ = world.create(branch, TRUNK, 0, draft=True)
    assert (world.checks(world.pulls[0], 60), world.review(world.pulls[0], 60)) == (
        Checks.NONE,
        Review.FINDINGS,
    )
    assert world.runner_minutes() == 0


def test_the_terminal_refuses_an_unknown_command_and_hides_the_lane_from_the_control() -> None:
    terminal = stage(scenario(Stratum.SINGLE_PUSH, 5), Arm.CONTROL)
    for agent in ("ben", "cleo"):
        terminal.clock.finish(agent)
    assert "error: no such command" in terminal("ada", "lane --wait")
    assert "lane" not in terminal("ada", "help")
    assert "error" in terminal("ada", "gh pr merge 9")


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ('{"is_error": false, "total_cost_usd": 0.25}', Session(0.25, finished=True)),
        ('{"is_error": true, "total_cost_usd": 0.25}', Session(0.25, finished=False)),
        ('{"is_error": true}', Session(0, finished=False)),
        ("no answer", Session(0, finished=False)),
    ],
)
def test_a_failed_session_keeps_its_cost(answer: str, expected: Session) -> None:
    assert read_session(answer) == expected


@pytest.mark.parametrize(
    ("limit", "earlier", "expected"),
    [(0.01, [], 1), (3.0, [], 3), (3.5, [1.0], 2), (1.0, [1.0], 0), (0.0, [], 0)],
)
def test_concurrent_episodes_stay_inside_the_budget(
    limit: float, earlier: list[float], expected: int
) -> None:
    budget, started, guard = Budget(limit, earlier), list[int](), threading.Lock()

    def episode(number: int) -> None:
        if budget.start():
            with guard:
                started.append(number)
            time.sleep(0.005)
            budget.finish(1.0)

    threads = [threading.Thread(target=episode, args=(number,)) for number in range(8)]
    for one in threads:
        one.start()
    for one in threads:
        one.join(timeout=10)
    assert (len(started), any(one.is_alive() for one in threads)) == (expected, False)


def test_the_score_compares_pairs_only() -> None:
    lane = replace(PAIR, arm=Arm.LANE.value, points=240, runner_minutes=190)
    found = compare([PAIR, lane, replace(PAIR, seed=2)])
    assert found["agents.target_pairs"] == 1
    assert round(found["agents.target_points_saving_percent"], 6) == 20
    assert round(found["agents.target_saving_percent"], 6) == 5


@pytest.mark.parametrize(("wins", "losses", "p"), [(0, 0, 1), (5, 0, 1 / 32), (1, 1, 0.75)])
def test_sign_test(wins: int, losses: int, p: float) -> None:
    assert sign_test(wins, losses) == p
