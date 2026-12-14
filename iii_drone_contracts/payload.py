"""Payload command parameters (``payload.gripper.open``, ``payload.gripper.close``)."""

from __future__ import annotations

from pydantic import StrictBool

from .envelopes import ContractModel


class GripperCommandParameters(ContractModel):
    """``CommandRequest.parameters`` of the gripper commands.

    ``operator_override`` is set only by the GC frontend's Open and Close
    buttons (the operator's own decision). The Runtime API then sends the
    command to the charger/gripper node whatever the mission or custom
    operation state and without its Open check, with the node service's
    ``operator_override`` set: the node skips its OPEN gate (PX4's flight with
    upward thrust, the board's reported state), logs a WARN naming the state
    it overrode, and keeps an overridden OPEN until a CLOSE. Every other
    client (mission trees, the MCP, ``iii payload gripper``) leaves it false
    and meets the gates; the Runtime's ``/cli/commands`` refuses it.
    """

    operator_override: StrictBool = False
