"""Plain text of III's lifecycle operations and service states: one renderer.

The system daemon reports every lifecycle operation (boot, start, stop,
restart, shutdown, a service command) as an operation of steps
(``LifecycleOperation`` in :mod:`iii_drone_contracts.lifecycle`, the same
dictionary here). The GUI shows its steps; every text client (the III CLI on
the runtime host and routed from a ground computer, the MCP tools) prints them
with this module, so the CLI and the GUI show the same steps and states.

A step's state is one of:

- ``pending``: not reached yet;
- ``running``: in progress, within its deadline (starting, configuring,
  waiting for a topic): never an error;
- ``waiting``: the operation ended with it still coming up and nothing failed
  (a boot-level entity not ready yet; ``iii system start`` waits for it);
- ``done``, ``skipped``;
- ``failed``: a real failure: a transition failed, a process exited, or a
  deadline passed.

A service's state (the daemon's ``state`` in each service status) is
``ready``, ``starting`` (alive and within its readiness deadline),
``not_ready`` (alive, past its deadline), ``stopped`` (never started in this
boot or stopped on purpose) or ``exited`` (its process ended on its own); only
``not_ready`` and ``exited`` are failures.

Standard library only: the CLI loads it by file, without the Contracts
package and pydantic.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Mapping

SCHEMA = "iii.lifecycle-operation/v1"

STEP_STATES = ("pending", "running", "waiting", "done", "failed", "skipped")
FINAL_STEP_STATES = ("waiting", "done", "failed", "skipped")
OPERATION_STATES = ("queued", "running", "succeeded", "failed")
FINAL_OPERATION_STATES = ("succeeded", "failed")

SERVICE_STATES = ("ready", "starting", "not_ready", "stopped", "exited")
FAILED_SERVICE_STATES = ("not_ready", "exited")

_STATE_WORDS = {
    "pending": "pending",
    "running": "running",
    "waiting": "waiting",
    "done": "done",
    "failed": "FAILED",
    "skipped": "skipped",
}


def is_final(operation: Mapping[str, Any] | None) -> bool:
    return isinstance(operation, Mapping) and operation.get("state") in FINAL_OPERATION_STATES


# -- services -------------------------------------------------------------------------


def service_state(service: Mapping[str, Any]) -> tuple[str, str | None, bool]:
    """``(state, detail, failed)`` of a daemon service status.

    The daemon's own ``state`` wins; an older daemon's status (``alive``,
    ``ready``, ``reason``, ``exits``) is read without calling a starting
    process an error.
    """
    state = service.get("state")
    detail = service.get("state_detail") or service.get("reason")
    if state in SERVICE_STATES:
        if state == "ready":
            detail = None
        return str(state), (str(detail) if detail else None), state in FAILED_SERVICE_STATES
    if service.get("ready"):
        return "ready", None, False
    if service.get("alive"):
        return "starting", (str(detail) if detail else None), False
    if service.get("exits") and service.get("next_restart_in_s") is not None:
        return "exited", f"restarting in {float(service['next_restart_in_s']):.1f} s", True
    return "stopped", None, False


def service_state_text(service: Mapping[str, Any]) -> str:
    """One readable state of a daemon service: ``starting (waiting for /fmu/...)``."""
    state, detail, _failed = service_state(service)
    text = state.replace("_", " ")
    if detail:
        text += f" ({detail})"
    restarts = service.get("restarts")
    if restarts:
        text += f", restarted automatically {restarts}x"
    return text


# -- operations -----------------------------------------------------------------------


def _seconds(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def operation_title(operation: Mapping[str, Any]) -> str:
    return str(operation.get("title") or operation.get("command") or "Lifecycle operation")


def step_text(step: Mapping[str, Any]) -> str:
    """``Boot: DDS agent (micro_ros_agent) - done: ready (2.1 s)``."""
    phase = step.get("phase")
    label = str(step.get("label") or step.get("id") or "step")
    state = str(step.get("state") or "pending")
    text = f"{phase}: {label}" if phase else label
    text += f" - {_STATE_WORDS.get(state, state)}"
    detail = step.get("detail")
    if detail:
        text += f": {detail}"
    elapsed = _seconds(step.get("elapsed_s"))
    if state in FINAL_STEP_STATES and state != "skipped" and elapsed is not None:
        text += f" ({elapsed:.1f} s)"
    return text


def operation_header(operation: Mapping[str, Any]) -> str:
    title = operation_title(operation)
    source = operation.get("source")
    text = title + (f" (requested from {source})" if source else "")
    if operation.get("state") == "queued":
        behind = operation.get("queued_behind")
        text += f": queued behind {behind}" if behind else ": queued"
    return text


def operation_outcome(operation: Mapping[str, Any]) -> list[str]:
    """The result lines of a finished operation (empty while it runs)."""
    if not is_final(operation):
        return []
    title = operation_title(operation)
    elapsed = _seconds(operation.get("elapsed_s"))
    took = f" in {elapsed:.1f} s" if elapsed is not None else ""
    lines: list[str] = []
    if operation.get("state") == "succeeded":
        line = f"{title} succeeded{took}."
        if operation.get("result"):
            line += f" {operation['result']}"
        lines.append(line)
    else:
        after = f" after {elapsed:.1f} s" if elapsed is not None else ""
        lines.append(f"{title} FAILED{after}: {operation.get('error') or 'see the failed steps'}")
        for step in operation.get("steps") or []:
            if isinstance(step, Mapping) and step.get("state") == "failed":
                lines.append(f"  failed: {step_text(step)}")
    for step in operation.get("steps") or []:
        if isinstance(step, Mapping) and step.get("state") == "waiting":
            lines.append(f"  still coming up: {step_text(step)}")
    for warning in operation.get("warnings") or []:
        lines.append(f"  warning: {warning}")
    return lines


def operation_status_line(operation: Mapping[str, Any] | None) -> str | None:
    """One status line on the running (else the latest) lifecycle operation."""
    if not isinstance(operation, Mapping):
        return None
    title = operation_title(operation)
    elapsed = _seconds(operation.get("elapsed_s"))
    state = operation.get("state")
    if state == "queued":
        return f"Lifecycle operation: {operation_header(operation)}"
    if state == "running":
        running = [
            step for step in operation.get("steps") or []
            if isinstance(step, Mapping) and step.get("state") == "running"
        ]
        text = f"Lifecycle operation: {title} running" + (f" for {elapsed:.0f} s" if elapsed is not None else "")
        if running:
            text += f" - {step_text(running[-1])}"
        return text + " (iii system progress --follow shows every step)"
    took = f" in {elapsed:.1f} s" if elapsed is not None else ""
    if state == "succeeded":
        return f"Last lifecycle operation: {title} succeeded{took}"
    return f"Last lifecycle operation: {title} FAILED{took}: {operation.get('error') or 'see iii system progress'}"


class OperationPrinter:
    """The lines to print for what changed in an operation since the last snapshot.

    Feed it every snapshot of one operation (``lines(operation)``). A step's
    state change is printed at once; a running step's new detail (what it waits
    for) at most every ``detail_interval_s``; while nothing changes, one
    ``still running`` line every ``heartbeat_s``; the outcome once at the end.
    """

    def __init__(
        self,
        *,
        detail_interval_s: float = 5.0,
        heartbeat_s: float = 15.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._detail_interval_s = detail_interval_s
        self._heartbeat_s = heartbeat_s
        self._clock = clock
        self._operation_id: str | None = None
        self._seen: dict[str, tuple[str, str | None]] = {}
        self._detail_printed: dict[str, float] = {}
        self._header: str | None = None
        self._last_line = clock()
        self._finished = False

    @property
    def finished(self) -> bool:
        return self._finished

    def _stamp(self, operation: Mapping[str, Any]) -> str:
        elapsed = _seconds(operation.get("elapsed_s")) or 0.0
        return f"  [{elapsed:6.1f} s] "

    def lines(self, operation: Mapping[str, Any] | None) -> list[str]:
        if not isinstance(operation, Mapping) or self._finished:
            return []
        now = self._clock()
        if operation.get("id") != self._operation_id:
            self._operation_id = operation.get("id")
            self._seen.clear()
            self._detail_printed.clear()
            self._header = None
        out: list[str] = []
        header = operation_header(operation)
        if header != self._header:
            out.append(header + ":" if operation.get("state") != "queued" else header)
            self._header = header
        stamp = self._stamp(operation)
        for step in operation.get("steps") or []:
            if not isinstance(step, Mapping):
                continue
            key = str(step.get("id"))
            state = str(step.get("state") or "pending")
            detail = step.get("detail")
            previous = self._seen.get(key)
            if previous is None and state == "pending":
                self._seen[key] = (state, detail)
                continue
            if previous is not None and previous == (state, detail):
                continue
            if previous is not None and previous[0] == state and state == "running":
                # Only the detail of a running step changed: not more often than this.
                if now - self._detail_printed.get(key, float("-inf")) < self._detail_interval_s:
                    continue
            self._seen[key] = (state, detail)
            self._detail_printed[key] = now
            out.append(stamp + step_text(step))
        if is_final(operation):
            out.extend(operation_outcome(operation))
            self._finished = True
        elif not out and now - self._last_line >= self._heartbeat_s:
            running = [
                str(step.get("label") or step.get("id"))
                for step in operation.get("steps") or []
                if isinstance(step, Mapping) and step.get("state") == "running"
            ]
            out.append(stamp + ("still running: " + ", ".join(running) if running else "still working"))
        if out:
            self._last_line = now
        return out
