"""Keeps background tasks alive and watches the database. Messages of failures are never stored, only the type."""
import asyncio
import time
from typing import Callable


class Supervisor:
    """Runs named tasks forever: a task that fails or returns is restarted with a growing delay (1 s, 2 s, ... max)."""

    def __init__(self, sleep=asyncio.sleep, clock: Callable[[], float] = time.monotonic,
                 max_backoff_s: float = 60.0, healthy_after_s: float = 60.0):
        self._sleep = sleep
        self._clock = clock
        self._max_backoff = max_backoff_s
        self._healthy_after = healthy_after_s
        self._states: dict[str, dict] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    def start(self, name: str, factory) -> None:
        self._states[name] = {"status": "up", "restarts": 0, "last_error": None}
        self._tasks[name] = asyncio.create_task(self._run(name, factory))

    def state(self, name: str) -> dict:
        return dict(self._states[name])

    def states(self) -> dict:
        return {name: dict(state) for name, state in self._states.items()}

    async def stop(self) -> None:
        for task in self._tasks.values():
            task.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)
        for state in self._states.values():
            state["status"] = "stopped"

    async def _run(self, name: str, factory) -> None:
        state = self._states[name]
        backoff = 1.0
        while True:
            started = self._clock()
            state["status"] = "up"
            try:
                await factory()
                error = "returned"
            except asyncio.CancelledError:
                state["status"] = "stopped"
                raise
            except Exception as exc:
                error = type(exc).__name__
            if self._clock() - started >= self._healthy_after:
                backoff = 1.0
            state["restarts"] += 1
            state["last_error"] = error
            state["status"] = "recovering"
            await self._sleep(backoff)
            backoff = min(backoff * 2, self._max_backoff)


async def database_watchdog(probe, interval_s: float, exit_after: int, exit_fn, sleep, state: dict) -> None:
    """Probe the database forever. With exit_after > 0, ask the process to exit after that many failures in a row,
    so the container's restart policy brings up a fresh one. Off by default (exit_after = 0)."""
    while True:
        try:
            await asyncio.to_thread(probe)
            state["consecutive_failures"] = 0
            state["last_error"] = None
            state["last_ok"] = time.time()
        except Exception as exc:
            state["consecutive_failures"] = state.get("consecutive_failures", 0) + 1
            state["last_error"] = type(exc).__name__
            if exit_after and state["consecutive_failures"] >= exit_after:
                exit_fn()
        await sleep(interval_s)
