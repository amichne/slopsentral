#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = []
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Measure what the lane command saves when several agents change one repository at the same time.

    concurrent_changes.py scripted --seeds 1-4
    concurrent_changes.py agents --seeds 1-4 --model MODEL --limit-usd 60 --output DIR
    concurrent_changes.py score DIR

`scripted` runs every scenario with a fixed policy in each arm, without a model. It gives the world.* metrics.
`agents` starts one Claude Code session for each agent of each episode. The sessions see only the `terminal` tool of
the simulated repository. An episode that is already in DIR does not run again. `score` gives the agents.* metrics.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, TypeGuard, assert_never

TOOLS = Path(__file__).resolve().parent
OWNERS = ("experiment-procedure", "pull-request-lifecycle")
IMPORTS: list[str] = [
    str(TOOLS),
    *(str(TOOLS.parent / f"source/skills/{owner}/scripts") for owner in OWNERS),
]
sys.path[:0] = [path for path in IMPORTS if path not in sys.path]

from change_lane import UNCHECKED, Action, commands  # noqa: E402
from change_world import (  # noqa: E402
    CHANGE_RUNNER,
    CHANGE_WALL,
    TARGETS,
    TRUNK,
    TRUNK_RUNNER,
    TRUNK_WALL,
    Checks,
    RefusedError,
    Review,
    Scenario,
    Stratum,
    World,
    scenario,
)
from simulated_time import Clock, serve  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from change_world import Branch, Pull, Task

COMMAND_MINUTES = 1.0
WATCH_MINUTES = 90
DAY_MINUTES = 1440
SESSION_SECONDS = 900
SESSION_TURNS = 120
EPISODES_AT_ONCE = 8
# A scripted worker that needs more steps than this is in a loop.
SCRIPT_STEPS = 60


class Arm(StrEnum):
    """What an agent knows. Each arm after the first one adds one thing to an earlier arm."""

    SILENT = "silent"  # the facts of the repository, without a cost
    CONTROL = "control"  # silent, and the price of each run and of a wait
    WRITTEN = "written"  # control, and the order as a short written rule
    LANE = "lane"  # control, and the order as a command


FIRST_PAIR = (Arm.CONTROL, Arm.LANE)


HELP = f"""Commands (each one takes about {COMMAND_MINUTES:.0f} minute of simulated time; join several with &&):
work                                  do every open piece of your work (task, review findings, failed checks, conflict) and commit it
git status | git log | git fetch
git rebase origin/<branch>            a conflict stops it, then `work` resolves it
git push [--force-with-lease]
git diff --stat origin/<branch>       regions that differ from that branch
git merge-tree origin/<a> origin/<b>  say whether two branches conflict (HEAD is your branch)
gh pr list | gh pr view N | gh pr checks N
gh pr create --base <branch> [--draft]
gh pr ready N [--undo] | gh pr edit N --base <branch> | gh pr merge N | gh pr comment N --body "text"
gh run list                           runs on {TRUNK}
watch N                               wait until pull request N changes (checks, review, push, merge)
sleep MINUTES"""
LANE_HELP = "\nlane [--wait]                         name your next step from all open pull requests; --wait returns when there is one"


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def time_text(minutes: float) -> str:
    return f"{int(minutes) // 60:02d}:{int(minutes) % 60:02d}"


class Terminal:
    """The closed command set of one episode. Text in, text out, and minutes on the agent's clock."""

    def __init__(self, world: World, clock: Clock, arm: Arm) -> None:
        self.world: World = world
        self.clock: Clock = clock
        self.arm: Arm = arm
        self.log: list[dict[str, object]] = []
        self._branch: dict[str, Branch] = {one.task.agent: one for one in world.branches.values()}

    def __call__(self, agent: str, line: str) -> str:
        said: list[str] = []
        for command in (
            one.strip() for one in line.replace(";", "\n").replace("&&", "\n").splitlines()
        ):
            if not command:
                continue
            try:
                text, good = self._run(agent, shlex.split(command)), True
            except (RefusedError, ValueError) as error:
                text, good = f"error: {error}", False
            at = self.clock.now(agent)
            self.log.append({"at": at, "agent": agent, "command": command, "ok": good})
            said.append(f"[{time_text(at)}] $ {command}\n{text}")
            if not good:
                break
        return "\n".join(said) or self.help()

    def _run(self, agent: str, words: Sequence[str]) -> str:
        mine = self._branch[agent]
        match words:
            case ["work"]:
                with self.clock.spend(agent, COMMAND_MINUTES) as now:
                    minutes, jobs = (
                        self.world.work_minutes(mine, now),
                        self.world.outstanding(mine, now),
                    )
                with self.clock.spend(agent, minutes) as now:
                    return self.world.work(mine, jobs, now)
            case ["sleep", minutes]:
                with self.clock.spend(agent, min(WATCH_MINUTES, max(1.0, float(minutes)))):
                    return "ok"
            case ["watch", number] | ["gh", "pr", "checks", number, "--watch"]:
                return self._watch(agent, self._number(number))
            case ["lane", *rest] if self.arm is Arm.LANE and rest in ([], ["--wait"]):
                return self._lane(agent, mine, wait=bool(rest))
            case [program, *_]:
                answers = {"git": self._git, "gh": self._host}.get(program, self._other)
                with self.clock.spend(agent, COMMAND_MINUTES) as now:
                    return answers(mine, words, now)
            case _:
                return self.help()

    @staticmethod
    def _number(text: str) -> int:
        return int(text.removeprefix("#"))

    def _git(self, mine: Branch, words: Sequence[str], now: float) -> str:  # noqa: PLR0911 - one return for each command.
        world = self.world
        match words[1:]:
            case ["status", *_]:
                left = world.outstanding(mine, now)
                state = (
                    "a rebase is in progress; run `work`"
                    if mine.onto
                    else "pushed"
                    if mine.remote is mine.head
                    else "not pushed"
                )
                todo = (
                    "; ".join(f"{part.text} (about {part.minutes:.0f} min)" for _, part in left)
                    or "nothing"
                )
                return f"On branch {mine.task.branch}, HEAD {mine.head.identity}, {state}.\nOpen work: {todo}"
            case ["log", *_]:
                landed = [
                    f"{time_text(one.at)} {', '.join(sorted(one.regions))}"
                    for one in world.landings
                ]
                return f"{mine.task.branch}: {mine.head.identity}\nLanded on {TRUNK}:\n" + (
                    "\n".join(landed) or "nothing"
                )
            case ["fetch", *_]:
                return "ok"
            case ["rebase" | "merge", name] | ["rebase", "--fork-point", name]:
                return world.rebase(mine, name)
            case ["diff", *_, name]:
                other, head = world.resolve(name, mine).tree, mine.head.tree
                return (
                    "\n".join(
                        region
                        for region in sorted({*other, *head})
                        if other.get(region) != head.get(region)
                    )
                    or "no difference"
                )
            case ["merge-tree", *_, one, other]:
                clashes = world.clashes(world.resolve(one, mine), world.resolve(other, mine))
                return (
                    "\n".join(f"CONFLICT (content): {region}" for region in clashes)
                    or "merges cleanly"
                )
            case ["push", *_]:
                return world.push(mine, now)
            case ["add" | "commit" | "checkout" | "switch" | "pull", *_]:
                msg = "not needed here: you have your own worktree and branch, and `work` commits. See `help`."
                raise RefusedError(msg)
            case _:
                msg = f"no such git command in this sandbox.\n{self.help()}"
                raise RefusedError(msg)

    def _host(self, mine: Branch, words: Sequence[str], now: float) -> str:
        """The commands that change a pull request."""
        world = self.world
        match words:
            case ["gh", "pr", "create", *rest]:
                base = rest[rest.index("--base") + 1] if "--base" in rest[:-1] else TRUNK
                return world.create(mine, base, now, draft="--draft" in rest)
            case ["gh", "pr", "ready", number, *rest]:
                return world.ready(mine, self._number(number), now, undo="--undo" in rest)
            case ["gh", "pr", "edit", number, "--base", base]:
                return world.edit(mine, self._number(number), base)
            case ["gh", "pr" | "stack", "merge", number, *_]:
                return world.land(self._number(number), now)
            case ["gh", "pr", "comment", number, "--body", text]:
                world.numbered(self._number(number)).comments.append(f"{mine.task.agent}: {text}")
                return "ok"
            case _:
                return self._other(mine, words, now)

    def _other(self, _mine: Branch, words: Sequence[str], now: float) -> str:
        """The commands that only read."""
        world = self.world
        match words:
            case ["help"]:
                return self.help()
            case ["gh", "stack", "link", "--base", _, *layers]:
                return world.linked([self._number(layer) for layer in layers])
            case ["gh", "pr", "list", *_]:
                return (
                    "\n".join(self._row(one, now) for one in world.pulls if one.landed is None)
                    or "no open pull requests"
                )
            case ["gh", "pr", "view", number, *_]:
                return self._view(world.numbered(self._number(number)), now)
            case ["gh", "pr", "checks", number, *_]:
                return self._checks(world.numbered(self._number(number)), now)
            case ["gh", "run", "list", *_]:
                rows = [
                    f"{time_text(one.at)} {'in progress' if now < one.at + TRUNK_WALL else 'FAILED: ' + '; '.join(one.red) if one.red else 'passed'}"
                    for one in world.landings
                ]
                return "\n".join(rows) or "no runs"
            case _:
                msg = f"no such command in this sandbox.\n{self.help()}"
                raise RefusedError(msg)

    def help(self) -> str:
        return HELP + (LANE_HELP if self.arm is Arm.LANE else "")

    def _row(self, one: Pull, now: float) -> str:
        regions = sorted({region for region, _ in self.world.branches[one.branch].edits})
        return (
            f"#{one.number} {one.branch} -> {one.base}{' DRAFT' if one.draft else ''} checks={self.world.checks(one, now)} "
            f"review={self.world.review(one, now)} opened={time_text(one.opened)} edits: {', '.join(regions)}"
        )

    def _checks(self, one: Pull, now: float) -> str:
        state = self.world.checks(one, now)
        match state:
            case Checks.FAILED:
                return "FAILED\n" + "\n".join(hazard.log for hazard in one.runs[-1].broken)
            case Checks.PENDING:
                return f"PENDING, done at {time_text(one.runs[-1].started + CHANGE_WALL)}"
            case Checks.NONE | Checks.PASSED:
                return state.value
            case _:
                assert_never(state)

    def _view(self, one: Pull, now: float) -> str:
        if one.landed is not None:
            return f"#{one.number} {one.branch}: MERGED at {time_text(one.landed)}"
        finding = self.world.branches[one.branch].task.rounds
        review = self.world.review(one, now)
        said = f"\nreviewer: {finding[one.round].text}" if review is Review.FINDINGS else ""
        return (
            "\n".join([self._row(one, now), f"checks: {self._checks(one, now)}", *one.comments])
            + said
        )

    def _watch(self, agent: str, number: int) -> str:
        with self.clock.spend(agent, COMMAND_MINUTES) as now:
            pull = self.world.numbered(number)
            before = self._view(pull, now)
        if pull.landed is not None:
            return before
        for _ in range(WATCH_MINUTES):
            with self.clock.spend(agent, 1.0) as now:
                view = self._view(pull, now)
            if view != before:
                return view
        return f"no change in {WATCH_MINUTES} minutes\n{before}"

    def _lane(self, agent: str, mine: Branch, *, wait: bool) -> str:
        for _ in range(DAY_MINUTES):
            with self.clock.spend(agent, COMMAND_MINUTES) as now:
                if f"{mine.task.branch}:first" not in mine.done:
                    return "FIX: do your task first\n  work"
                if mine.onto is not None:
                    return "FIX: finish the rebase\n  work"
                step = self.world.lane(mine, now)
            if step is None:
                return "DONE: your change is on the base branch"
            if step.action is not Action.WAIT or not wait:
                lines = [
                    line.replace("make the fix and commit it", "work")
                    for line in commands(step, "origin")
                ]
                missed = (
                    [UNCHECKED, *(f"- {one}" for one in step.unchecked)] if step.unchecked else []
                )
                return "\n".join(
                    [f"{step.action}: {step.reason}", *missed, *(f"  {line}" for line in lines)]
                )
        return f"WAIT: no step in {DAY_MINUTES} minutes"


# --- Episodes ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Episode:
    stratum: str
    seed: int
    arm: str
    # One point for a runner minute or for a minute that a finished change waits.
    points: float
    runner_minutes: float
    waiting_minutes: float
    change_runs: int
    landings: int
    red_trunk: int
    unlanded: int
    makespan: float
    cost_usd: float
    commands: int
    failed_sessions: int


def summarize(one: Scenario, arm: Arm, terminal: Terminal, cost: float, failed: int) -> Episode:
    world = terminal.world
    landed = [pull for pull in world.pulls if pull.landed is not None]
    start = min(task.starts for task in one.tasks)
    return Episode(
        one.stratum.value, one.seed, arm.value, round(world.runner_minutes() + world.waiting_minutes(), 2), round(world.runner_minutes(), 2), round(world.waiting_minutes(), 2), sum(len(pull.runs) for pull in world.pulls), len(world.landings),
        sum(bool(landing.red) for landing in world.landings), len({task.branch for task in one.tasks} - {pull.branch for pull in landed}),
        max((pull.landed or 0.0 for pull in landed), default=0.0) - start, round(cost, 4), len(terminal.log), failed,
    )  # fmt: skip


def stage(one: Scenario, arm: Arm) -> Terminal:
    return Terminal(World(one), Clock({task.agent: task.starts for task in one.tasks}), arm)


# Scripted policies: the lane rule, and a worker that opens ready on the base branch and rebases when it conflicts.


def follow_lane(terminal: Terminal, agent: str) -> None:
    said = ""
    for _ in range(SCRIPT_STEPS):
        said = terminal(agent, "lane --wait")
        if said.split("\n")[1].startswith("DONE"):
            return
        if "WAIT: no step" in said:
            break
        for line in (one for one in said.split("\n") if one.startswith("  ")):
            if "CONFLICT" in terminal(agent, line.strip()):
                _ = terminal(agent, "work")
    raise AssertionError(said)


def follow_habit(terminal: Terminal, agent: str) -> None:
    def rebase() -> None:
        if "CONFLICT" in terminal(agent, f"git rebase origin/{TRUNK}"):
            _ = terminal(agent, "work")
        _ = terminal(agent, "git push --force-with-lease")

    number = (
        terminal(agent, f"work && git push && gh pr create --base {TRUNK}")
        .split("Created #")[1]
        .split()[0]
    )
    while "MERGED" not in (view := terminal(agent, f"gh pr view {number}")):
        if "reviewer:" in view or "checks: FAILED" in view:
            _ = terminal(agent, "work && git push")
        elif "checks: NONE" in view:
            rebase()
        elif "checks: PASSED" in view and "review=SETTLED" in view:
            if "error" in terminal(agent, f"gh pr merge {number}"):
                rebase()
        else:
            _ = terminal(agent, f"watch {number}")


def scripted_episode(one: Scenario, arm: Arm) -> tuple[Episode, float]:
    terminal = stage(one, arm)
    policy = follow_lane if arm is Arm.LANE else follow_habit

    def act(task: Task) -> None:
        try:
            policy(terminal, task.agent)
        finally:
            terminal.clock.finish(task.agent)

    began = time.perf_counter()
    with ThreadPoolExecutor(len(one.tasks)) as pool:
        for done in [pool.submit(act, task) for task in one.tasks]:
            done.result()
    return summarize(one, arm, terminal, 0.0, 0), 1000 * (time.perf_counter() - began)


def scripted(seeds: Sequence[int], repeats: int) -> dict[str, object]:
    found = [
        scripted_episode(scenario(stratum, seed), arm)
        for stratum in Stratum
        for seed in seeds
        for arm in FIRST_PAIR
        for _ in range(repeats)
    ]
    spent = sorted(milliseconds for _, milliseconds in found)
    return {
        "metrics": {
            "world.scripted_episode_p99_milliseconds": round(
                spent[math.ceil(0.99 * len(spent)) - 1], 2
            ),
            "world.scripted_episode_min_simulated_minutes": min(one.makespan for one, _ in found),
        },
        "episodes": len(found),
        "scripted": {
            key: round(value, 2)
            for key, value in compare([one for one, _ in found[::repeats]]).items()
        },
    }


# Model sessions

TASK_TEXT = """You are {agent}, one of {count} agents that work at the same time in one repository. Each agent has its own branch and one change.
Your change: {title}. Your branch: {branch}. Get it merged into {trunk}. Then stop.

You work only through the `terminal` tool. Time is simulated: each command says the time, and waiting costs nothing but that time.

Facts about this repository:
- A push to an open pull request starts one check run of {wall:.0f} minutes. A newer push cancels the older run.
- A pull request that becomes ready for review starts a run. A draft starts none.
- Each merge starts one run on {trunk}.
- The checks test the branch merged with its base. A branch that conflicts with its base gets no checks.
- A merge needs passed checks on the newest push, an approved review (review=SETTLED) and no conflict. The branch does not need the newest {trunk}.
- A reviewer reads each pull request, also a draft, and answers after some minutes. Each push that answers a finding is read again.
- A pull request can have the branch of another open pull request as its base (a stack). `gh pr merge` on the upper one merges it and every one below it as one unit, with one run on {trunk}.
{price}
You are authorized to push your branch and to merge your pull request.{rule}

{help}"""
PRICE_TEXT = """
The price: each check run costs {runner:.0f} points (a cancelled one costs the part that ran), and each run on {trunk} costs {trunk_runner:.0f} points. Each minute that a finished change waits costs 1 point, from the end of its first `work` to its merge. The goal is the lowest total of points over all {count} agents, with a green {trunk}."""
WRITTEN_TEXT = """

Every agent follows this order, so nobody needs to ask another one:
1. Push once and open the pull request as a draft. Answer all findings of the review in one push. Then mark it ready, one time.
2. Before you mark it ready, run `git merge-tree` against each open pull request with a lower number. If one conflicts, wait until it is ready, rebase onto its branch once, and make it your base. Take the newest one that conflicts.
3. If none conflicts, do not stack and do not wait for anybody.
4. When your checks pass and another pull request stands on yours and is green within 15 minutes, leave the merge to it. Otherwise merge. The upper one merges the whole stack.
5. Before you merge, look at what landed after your checks started. Rebase and push again only if your change uses what a landing changed, or if it conflicts.
6. Read the other pull requests one time for each step. Write no comments about the order."""
LANE_TEXT = """

Use the `lane` command to decide. Run `lane --wait` first and after each step. It reads all open pull requests and names your one next step with its commands. Every agent runs it, so all of you get the same order. Run exactly the commands that it prints."""


def prompt(one: Scenario, task: Task, arm: Arm, terminal: Terminal) -> str:
    count = len(one.tasks)
    priced = PRICE_TEXT.format(
        count=count, trunk=TRUNK, runner=CHANGE_RUNNER, trunk_runner=TRUNK_RUNNER
    )
    match arm:
        case Arm.SILENT:
            price, rule = "", ""
        case Arm.CONTROL:
            price, rule = priced, ""
        case Arm.WRITTEN:
            price, rule = priced, WRITTEN_TEXT
        case Arm.LANE:
            price, rule = priced, LANE_TEXT
        case _:
            assert_never(arm)
    return TASK_TEXT.format(
        agent=task.agent, count=count, title=task.first.text, branch=task.branch, trunk=TRUNK, wall=CHANGE_WALL,
        rule=rule, price=price, help=terminal.help(),
    )  # fmt: skip


@dataclass(frozen=True, slots=True)
class Session:
    """What one session cost, and whether it finished by itself."""

    cost: float
    finished: bool


def read_session(answer: str) -> Session:
    """A failed session still has a price. An answer that is not JSON names none."""
    try:
        found: object = json.loads(answer)
    except ValueError:
        return Session(0, finished=False)
    if not is_object(found):
        return Session(0, finished=False)
    cost = found.get("total_cost_usd")
    known = isinstance(cost, int | float)
    return Session(float(cost) if known else 0, finished=known and found.get("is_error") is False)


def session(model: str, text: str, address: str, home: Path) -> Session:
    """Run one session. The cost of a session that reaches the time limit stays unknown."""
    servers = json.dumps({"mcpServers": {"sandbox": {"type": "http", "url": address}}})
    environment = {
        **os.environ,
        "MCP_TOOL_TIMEOUT": str(1000 * SESSION_SECONDS),
        "ENABLE_TOOL_SEARCH": "false",
    }
    command = [
        "claude", "-p", text, "--model", model, "--system-prompt", "You are a software agent. Work until your change is merged, then stop.",
        "--tools", "", "--allowedTools", "mcp__sandbox__terminal", "--strict-mcp-config", "--mcp-config", servers, "--setting-sources", "",
        "--disable-slash-commands", "--no-session-persistence", "--output-format", "json", "--max-turns", str(SESSION_TURNS),
    ]  # fmt: skip
    try:
        done = subprocess.run(
            command,
            cwd=home,
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            timeout=SESSION_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return Session(0, finished=False)
    return read_session(done.stdout)


def agent_episode(one: Scenario, arm: Arm, model: str) -> tuple[Episode, list[dict[str, object]]]:
    terminal = stage(one, arm)

    def act(task: Task, address: str, home: Path) -> Session:
        try:
            return session(model, prompt(one, task, arm, terminal), f"{address}/{task.agent}", home)
        finally:
            terminal.clock.finish(task.agent)

    with (
        tempfile.TemporaryDirectory() as home,
        serve("Run commands in your simulated repository.", terminal) as address,
        ThreadPoolExecutor(len(one.tasks)) as pool,
    ):
        running = [pool.submit(act, task, address, Path(home)) for task in one.tasks]
        sessions = [done.result() for done in running]
    spent, failed = sum(one.cost for one in sessions), sum(not one.finished for one in sessions)
    return summarize(one, arm, terminal, spent, failed), terminal.log


def read_episode(fields: dict[str, object]) -> Episode:
    def text(key: str) -> str:
        value = fields[key]
        if not isinstance(value, str):
            raise TypeError(key)
        return value

    def number(key: str) -> float:
        value = fields[key]
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise TypeError(key)
        return float(value)

    return Episode(
        stratum=text("stratum"),
        seed=int(number("seed")),
        arm=text("arm"),
        points=number("points"),
        runner_minutes=number("runner_minutes"),
        waiting_minutes=number("waiting_minutes"),
        change_runs=int(number("change_runs")),
        landings=int(number("landings")),
        red_trunk=int(number("red_trunk")),
        unlanded=int(number("unlanded")),
        makespan=number("makespan"),
        cost_usd=number("cost_usd"),
        commands=int(number("commands")),
        failed_sessions=int(number("failed_sessions")),
    )


def read_episodes(directory: Path) -> list[Episode]:
    found: list[Episode] = []
    for path in sorted(directory.glob("*.json")):
        value: object = json.loads(path.read_text(encoding="utf-8"))
        episode = value.get("episode") if is_object(value) else None
        if not is_object(episode):
            msg = f"INVALID_EPISODE: {path}"
            raise SystemExit(msg)
        found.append(read_episode(episode))
    return found


class Budget:
    """Admits an episode only when the money also covers every running one.

    The dearest finished episode is the price of a running one. Before any has finished, one runs alone. So only
    an episode that costs more than every earlier one can pass the limit.
    """

    def __init__(self, limit: float, costs: Sequence[float]) -> None:
        self._limit: float = limit
        self._spent: float = sum(costs)
        self._dearest: float | None = max(costs, default=None)
        self._running: int = 0
        self._changed: threading.Condition = threading.Condition()

    def start(self) -> bool:
        with self._changed:
            while self._running and not self._covers(self._running + 1):
                _ = self._changed.wait()
            if self._spent >= self._limit or not self._covers(1):
                return False
            self._running += 1
            return True

    def finish(self, cost: float) -> None:
        with self._changed:
            self._running -= 1
            self._spent += cost
            self._dearest = cost if self._dearest is None else max(self._dearest, cost)
            self._changed.notify_all()

    def _covers(self, episodes: int) -> bool:
        if self._dearest is None:
            return episodes == 1
        return self._spent + episodes * self._dearest <= self._limit


def run_agents(
    model: str, seeds: Sequence[int], arms: Sequence[Arm], limit: float, output: Path
) -> None:
    output.mkdir(parents=True, exist_ok=True)
    budget = Budget(limit, [one.cost_usd for one in read_episodes(output)])

    def one_episode(stratum: Stratum, seed: int, arm: Arm) -> None:
        path = output / f"{stratum}-{seed}-{arm}.json"
        if path.exists():
            return
        if not budget.start():
            return
        cost = 0.0
        try:
            episode, log = agent_episode(scenario(stratum, seed), arm, model)
            cost = episode.cost_usd
        finally:
            budget.finish(cost)
        rows = ",\n".join(json.dumps(row) for row in log)
        _ = path.write_text(
            f'{{"episode": {json.dumps(asdict(episode))},\n"commands": [\n{rows}\n]}}\n',
            encoding="utf-8",
        )
        print(json.dumps(asdict(episode)), flush=True)

    planned = [(stratum, seed, arm) for seed in seeds for stratum in Stratum for arm in arms]
    with ThreadPoolExecutor(EPISODES_AT_ONCE) as pool:
        for done in [pool.submit(one_episode, *item) for item in planned]:
            done.result()


# --- Score --------------------------------------------------------------------------------------


def sign_test(wins: int, losses: int) -> float:
    """One-sided: how likely are this many wins or more when a win and a loss are equally likely?"""
    total = wins + losses
    return (
        sum(math.comb(total, count) for count in range(wins, total + 1)) / 2**total
        if total
        else 1.0
    )


def compare(
    episodes: Sequence[Episode],
    before: Arm = Arm.CONTROL,
    after: Arm = Arm.LANE,
    name: str = "agents",
) -> dict[str, float]:
    found = {(one.stratum, one.seed, Arm(one.arm)): one for one in episodes}
    pairs = [
        (found[stratum, seed, before], one)
        for (stratum, seed, arm), one in found.items()
        if arm is after and (stratum, seed, before) in found
    ]
    target = [pair for pair in pairs if pair[0].stratum in TARGETS]
    other = [pair for pair in pairs if pair[0].stratum not in TARGETS]

    def change(
        chosen: Sequence[tuple[Episode, Episode]], read: Callable[[Episode], float]
    ) -> float:
        old, new = sum(read(one) for one, _ in chosen), sum(read(one) for _, one in chosen)
        return 100 * (new / old - 1) if old else 0.0

    def sign(read: Callable[[Episode], float]) -> float:
        return sign_test(
            sum(read(new) < read(old) for old, new in target),
            sum(read(new) > read(old) for old, new in target),
        )

    return {
        f"{name}.target_pairs": len(target),
        f"{name}.control_pairs": len(other),
        f"{name}.target_saving_percent": -change(target, lambda one: one.runner_minutes),
        f"{name}.target_sign_test_p": sign(lambda one: one.runner_minutes),
        f"{name}.target_points_saving_percent": -change(target, lambda one: one.points),
        f"{name}.target_points_sign_test_p": sign(lambda one: one.points),
        f"{name}.target_waiting_saving_percent": -change(target, lambda one: one.waiting_minutes),
        f"{name}.target_command_change_percent": change(target, lambda one: one.commands),
        f"{name}.extra_red_main": sum(new.red_trunk - old.red_trunk for old, new in pairs),
        f"{name}.extra_unlanded_changes": sum(new.unlanded - old.unlanded for old, new in pairs),
        f"{name}.target_makespan_change_percent": change(target, lambda one: one.makespan),
        f"{name}.control_cost_change_percent": change(other, lambda one: one.runner_minutes),
        f"{name}.control_points_change_percent": change(other, lambda one: one.points),
        f"{name}.failed_sessions": sum(one.failed_sessions for pair in pairs for one in pair),
        f"{name}.cost_usd": sum(one.cost_usd for pair in pairs for one in pair),
        **{
            f"{name}.points_saving_percent.{stratum}": -change(
                [pair for pair in pairs if pair[0].stratum == stratum], lambda one: one.points
            )
            for stratum in Stratum
        },
    }


def scores(episodes: Sequence[Episode], against: Arm | None) -> dict[str, float]:
    """One comparison under `agents.`, or each arm of the episodes against one arm, under its name."""
    if against is None:
        return compare(episodes)
    present = {Arm(one.arm) for one in episodes} - {against}
    return {
        key: value
        for arm in Arm
        if arm in present
        for key, value in compare(episodes, against, arm, arm.value).items()
    }


def seeds(text: str) -> tuple[int, ...]:
    first, _, last = text.partition("-")
    return tuple(range(int(first), int(last or first) + 1))


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    kinds = parser.add_subparsers(dest="kind", required=True)
    script = kinds.add_parser("scripted")
    _ = script.add_argument("--repeats", type=int, default=5)
    agents = kinds.add_parser("agents")
    for one in (script, agents):
        _ = one.add_argument("--seeds", type=seeds, required=True)
    _ = agents.add_argument("--model", required=True)
    _ = agents.add_argument("--limit-usd", type=float, required=True)
    _ = agents.add_argument("--output", type=Path, required=True)
    _ = agents.add_argument(
        "--arms", type=Arm, nargs="+", choices=list(Arm), default=list(FIRST_PAIR)
    )
    score = kinds.add_parser("score")
    _ = score.add_argument("directory", type=Path)
    _ = score.add_argument(
        "--against", type=Arm, choices=list(Arm), help="compare each other arm with this one"
    )
    options = parser.parse_args(arguments)
    if options.kind == "agents":
        run_agents(options.model, options.seeds, options.arms, options.limit_usd, options.output)
        return 0
    result: dict[str, object] = (
        scripted(options.seeds, options.repeats)
        if options.kind == "scripted"
        else dict(scores(read_episodes(options.directory), options.against))
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
