"""III's lifecycle operations: what the system daemon is doing, step by step.

The system daemon reports every lifecycle operation (boot, start, stop,
restart warm or cold, shutdown, a service command, auto-boot) as one
operation of steps, from the moment it is queued until it ends. The Runtime
API follows it and publishes the latest operation in the system domain
(``SystemDomainState.lifecycle_operation``), so the GUI shows its steps live
and finds a running operation again after a reload; the III CLI and the MCP
tools follow the same operation from the daemon and print it with
:mod:`iii_drone_contracts.lifecycle_text`. State words are explained there.

The models ignore unknown fields: a newer daemon may add some.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

LifecycleStepState = Literal["pending", "running", "waiting", "done", "failed", "skipped"]
LifecycleOperationState = Literal["queued", "running", "succeeded", "failed"]


class LifecycleStep(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    label: str
    # The part of the operation it belongs to (Shut down, Boot, Stop, Start, ...).
    phase: str | None = None
    # The node or service it acts on, if any.
    entity: str | None = None
    state: LifecycleStepState = "pending"
    # What it is doing or waiting for, or why it failed.
    detail: str | None = None
    started_at: datetime | None = None
    # Seconds since it started (until it ended), at the snapshot.
    elapsed_s: float | None = None


class LifecycleOperation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    command: str
    title: str
    state: LifecycleOperationState
    # Who asked: cli, gui, runtime-api, auto-boot.
    source: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    # The lifecycle command it waits behind while queued.
    queued_behind: str | None = None
    queued_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    # Seconds since it started (until it ended), at the snapshot.
    elapsed_s: float | None = None
    phases: list[str] = Field(default_factory=list)
    steps: list[LifecycleStep] = Field(default_factory=list)
    # A one-line result when it succeeded, the error when it failed.
    result: str | None = None
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)
    # The daemon's event sequence number at the snapshot (for followers).
    seq: int = 0
