"""Effects must follow simulated time, whatever thread is faster."""

from __future__ import annotations

import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from simulated_time import (  # noqa: E402 - the script directory is not an installed package.
    Clock,
    serve,
)


def test_effects_follow_simulated_time() -> None:
    clock = Clock({"slow": 0, "fast": 0})
    seen: list[tuple[float, str]] = []

    def act(agent: str, minutes: float, count: int) -> None:
        for _ in range(count):
            with clock.spend(agent, minutes) as now:
                seen.append((now, agent))
        clock.finish(agent)

    with ThreadPoolExecutor(2) as pool:
        for done in [pool.submit(act, "slow", 7, 10), pool.submit(act, "fast", 2, 40)]:
            done.result(timeout=10)
    assert seen == sorted(seen, key=lambda item: (item[0], item[1] != "slow"))
    assert len(seen) == 50


def test_an_effect_waits_until_an_earlier_agent_finishes() -> None:
    clock = Clock({"ada": 0, "ben": 5})
    done = threading.Event()

    def later() -> None:
        with clock.spend("ben", 1):
            done.set()

    worker = threading.Thread(target=later)
    worker.start()
    assert not done.wait(0.05)
    clock.finish("ada")
    assert done.wait(5)
    worker.join()


def test_a_finished_agent_cannot_act() -> None:
    clock = Clock({"ada": 0})
    clock.finish("ada")
    with pytest.raises(LookupError), clock.spend("ada", 1):
        pass


def test_the_server_gives_each_agent_its_own_terminal() -> None:
    opener = build_opener(ProxyHandler({}))

    def call(address: str, body: dict[str, object]) -> tuple[int, str]:
        request = Request(address, json.dumps(body).encode())  # noqa: S310 - a local address of this test.
        with opener.open(request, timeout=5) as response:
            return response.status, response.read().decode()

    with serve("Run it.", lambda agent, command: f"{agent} ran {command}") as address:
        status, text = call(
            f"{address}/ada",
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "terminal", "arguments": {"command": "ls"}},
            },
        )
        assert status == 200
        assert json.loads(text)["result"]["content"] == [{"type": "text", "text": "ada ran ls"}]
        assert call(
            f"{address}/ada", {"jsonrpc": "2.0", "method": "notifications/initialized"}
        ) == (202, "")
        assert (
            "error"
            in call(f"{address}/ada", {"jsonrpc": "2.0", "id": 2, "method": "resources/list"})[1]
        )
