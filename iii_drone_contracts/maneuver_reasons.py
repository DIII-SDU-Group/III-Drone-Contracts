"""Stable reason codes of maneuver goal refusals and failures (ROS-free mirror).

The one definition is ``iii_drone_interfaces/msg/ManeuverReasonCode.msg``;
this module mirrors it for clients without ROS (the Runtime API, the GUI's
contracts, the CLI, the MCP tools, the SIM harness). A test keeps the two
equal. Every maneuver action result (``reason_code``), every
``ManeuverGoalRejection``, the CustomOperation result (``error_code``) and the
Runtime API's operation result carry one of these next to the operator-readable
message, whose wording may change at any time: decide on the code.

Versioning: ``MANEUVER_REASON_CODES_VERSION`` increases when a code is added;
a code is never renamed, reused or removed. A code this module does not know
(a newer head) is a failure (``MANEUVER_FAILED``) or, at admission, a refusal
(``GOAL_REFUSED``): see ``classify``. An empty code means none was given (a
success, or a result from a head older than version 1).
"""

from __future__ import annotations

from enum import Enum

MANEUVER_REASON_CODES_VERSION = 1


class ManeuverReasonCode(str, Enum):
    # Refusals at goal admission.
    GOAL_REFUSED = "GOAL_REFUSED"
    INVALID_PARAMETERS = "INVALID_PARAMETERS"
    VEHICLE_NOT_READY = "VEHICLE_NOT_READY"
    NOT_IN_CONTROL = "NOT_IN_CONTROL"
    GRIPPER_NOT_READY = "GRIPPER_NOT_READY"
    TARGET_INVALID = "TARGET_INVALID"
    TARGET_TOO_CLOSE_TO_CONDUCTOR = "TARGET_TOO_CLOSE_TO_CONDUCTOR"
    NO_POWERLINE_OVERVIEW = "NO_POWERLINE_OVERVIEW"
    STRAIGHT_PATH_CONDUCTOR_GUARD = "STRAIGHT_PATH_CONDUCTOR_GUARD"
    BELOW_MINIMUM_ALTITUDE = "BELOW_MINIMUM_ALTITUDE"
    SERVER_UNAVAILABLE = "SERVER_UNAVAILABLE"
    MANEUVER_BUSY = "MANEUVER_BUSY"
    # Failures of an accepted goal.
    PLANNING_TIME_LIMIT = "PLANNING_TIME_LIMIT"
    PLANNER_NO_PATH = "PLANNER_NO_PATH"
    PLANNER_FAILED = "PLANNER_FAILED"
    TRANSIT_FOLLOWING_ERROR = "TRANSIT_FOLLOWING_ERROR"
    TERMINAL_CLEARANCE_EXHAUSTED = "TERMINAL_CLEARANCE_EXHAUSTED"
    TERMINAL_TRACKING_FAILED = "TERMINAL_TRACKING_FAILED"
    OBJECT_TRACKING_FAILED = "OBJECT_TRACKING_FAILED"
    CONTINUITY_REJECT = "CONTINUITY_REJECT"
    REFERENCE_LOSS = "REFERENCE_LOSS"
    CONSUMER_RELEASED = "CONSUMER_RELEASED"
    CANCELLED = "CANCELLED"
    MANEUVER_REMOVED = "MANEUVER_REMOVED"
    REFERENCE_OWNERSHIP_LOST = "REFERENCE_OWNERSHIP_LOST"
    MANEUVER_FAILED = "MANEUVER_FAILED"


# Codes a refusal at admission carries (a goal that never ran).
ADMISSION_REASON_CODES = frozenset({
    ManeuverReasonCode.GOAL_REFUSED,
    ManeuverReasonCode.INVALID_PARAMETERS,
    ManeuverReasonCode.VEHICLE_NOT_READY,
    ManeuverReasonCode.NOT_IN_CONTROL,
    ManeuverReasonCode.GRIPPER_NOT_READY,
    ManeuverReasonCode.TARGET_INVALID,
    ManeuverReasonCode.TARGET_TOO_CLOSE_TO_CONDUCTOR,
    ManeuverReasonCode.NO_POWERLINE_OVERVIEW,
    ManeuverReasonCode.STRAIGHT_PATH_CONDUCTOR_GUARD,
    ManeuverReasonCode.BELOW_MINIMUM_ALTITUDE,
    ManeuverReasonCode.SERVER_UNAVAILABLE,
    ManeuverReasonCode.MANEUVER_BUSY,
})


def classify(code: str | None, *, refused: bool = False) -> ManeuverReasonCode | None:
    """The known code for ``code``; an unknown (newer) code is MANEUVER_FAILED, or
    GOAL_REFUSED when the goal was refused at admission. None for an empty code."""
    if not code:
        return None
    try:
        return ManeuverReasonCode(code)
    except ValueError:
        return ManeuverReasonCode.GOAL_REFUSED if refused else ManeuverReasonCode.MANEUVER_FAILED
