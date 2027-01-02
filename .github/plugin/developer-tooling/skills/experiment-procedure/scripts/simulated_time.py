"""Simulated time for several agents at once, and the one terminal tool through which they act.

A command charges minutes to its agent's clock and never sleeps. An effect happens only when no other
active agent has an earlier clock, so the order of the effects follows simulated time and does not
depend on how fast a model answers. The world is a plain object that the effects change; it needs no
process, no network and no lock of its own.

    clock = Clock({"ada": 0, "ben": 5})
    with clock.spend("ada", 30):
        ...  # ada's clock is 30, and everything that ben did before minute 30 is done

`serve` gives each agent the address /<agent> of one local MCP server with a `terminal` tool.
"""

from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, TypeGuard, override

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping


class Clock:
    """One clock for each agent. A tie goes to the agent that the scenario names first."""

    def __init__(self, starts: Mapping[str, float]) -> None:
        self._now: dict[str, float] = dict(starts)
        self._rank: dict[str, int] = {agent: at for at, agent in enumerate(starts)}
        self._active: set[str] = set(starts)
        self._moved: threading.Condition = threading.Condition(threading.RLock())

    def now(self, agent: str) -> float:
        with self._moved:
            return self._now[agent]

    def _first(self, agent: str) -> bool:
        mine = (self._now[agent], self._rank[agent])
        return all(mine <= (self._now[other], self._rank[other]) for other in self._active)

    @contextmanager
    def spend(self, agent: str, minutes: float) -> Generator[float]:
        """Charge the minutes, then run the body alone at that time."""
        with self._moved:
            if agent not in self._active:
                raise LookupError(agent)
            self._now[agent] += minutes
            self._moved.notify_all()
            _ = self._moved.wait_for(lambda: self._first(agent))
            yield self._now[agent]

    def finish(self, agent: str) -> None:
        """The agent does nothing more, so nobody waits for it."""
        with self._moved:
            self._active.discard(agent)
            self._moved.notify_all()


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def answer(
    request: Mapping[str, object], describe: str, terminal: Callable[[str], str]
) -> dict[str, object] | None:
    """The result of one MCP request, or None for a notification."""
    if "id" not in request:
        return None
    method, parameters = request.get("method"), request.get("params")
    fields = parameters if is_object(parameters) else {}
    result: dict[str, object]
    match method:
        case "initialize":
            result = {
                "protocolVersion": fields.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "sandbox", "version": "1"},
            }
        case "tools/list":
            schema = {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            }
            result = {
                "tools": [{"name": "terminal", "description": describe, "inputSchema": schema}]
            }
        case "tools/call":
            arguments = fields.get("arguments")
            command = arguments.get("command") if is_object(arguments) else None
            result = {
                "content": [
                    {
                        "type": "text",
                        "text": terminal(command)
                        if isinstance(command, str)
                        else "command must be a text",
                    }
                ]
            }
        case _:
            return {
                "jsonrpc": "2.0",
                "id": request["id"],
                "error": {"code": -32601, "message": f"no method {method}"},
            }
    return {"jsonrpc": "2.0", "id": request["id"], "result": result}


@contextmanager
def serve(describe: str, terminal: Callable[[str, str], str]) -> Generator[str]:
    """Serve `terminal(agent, command)` on a free local port. Yields the address without the agent."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version: str = "HTTP/1.1"

        def _send(self, status: HTTPStatus, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            _ = self.wfile.write(body)

        def do_POST(self) -> None:
            agent = self.path.strip("/")
            request: object = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            found = (
                answer(request, describe, lambda command: terminal(agent, command))
                if is_object(request)
                else None
            )
            self._send(
                HTTPStatus.ACCEPTED if found is None else HTTPStatus.OK,
                b"" if found is None else json.dumps(found).encode(),
            )

        def do_GET(self) -> None:
            # The server never starts a message, so a client gets no event stream.
            self._send(HTTPStatus.METHOD_NOT_ALLOWED, b"")

        @override
        def log_message(self, format: str, *args: object) -> None:
            """Write no access log."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
