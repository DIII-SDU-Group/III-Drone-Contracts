"""The ROS-free reason codes mirror the one definition in ManeuverReasonCode.msg."""

from __future__ import annotations

from pathlib import Path
import re

import pytest

from iii_drone_contracts import (
    ADMISSION_REASON_CODES,
    MANEUVER_REASON_CODES_VERSION,
    CustomOperationResult,
    ManeuverReasonCode,
)
from iii_drone_contracts.maneuver_reasons import classify


def _interface_message() -> Path | None:
    here = Path(__file__).resolve()
    for root in here.parents:
        candidate = root / "III-Drone-Interfaces" / "msg" / "ManeuverReasonCode.msg"
        if candidate.is_file():
            return candidate
        candidate = root / "src" / "III-Drone-Interfaces" / "msg" / "ManeuverReasonCode.msg"
        if candidate.is_file():
            return candidate
    return None


def test_the_mirror_equals_the_interface_constants():
    message = _interface_message()
    if message is None:
        pytest.skip("iii_drone_interfaces sources not next to the contracts")
    text = message.read_text()
    version = re.search(r"^uint16 VERSION=(\d+)$", text, re.M)
    assert version and int(version.group(1)) == MANEUVER_REASON_CODES_VERSION
    constants = dict(re.findall(r'^string ([A-Z_]+)="([A-Z_]*)"$', text, re.M))
    assert constants.pop("NONE") == ""
    # Each constant's value is its own name.
    assert all(name == value for name, value in constants.items())
    assert set(constants) == {code.value for code in ManeuverReasonCode}


def test_admission_codes_are_known_codes():
    assert ADMISSION_REASON_CODES <= set(ManeuverReasonCode)
    assert ManeuverReasonCode.TARGET_TOO_CLOSE_TO_CONDUCTOR in ADMISSION_REASON_CODES
    assert ManeuverReasonCode.TRANSIT_FOLLOWING_ERROR not in ADMISSION_REASON_CODES


def test_classify_treats_an_unknown_newer_code_as_the_generic_outcome():
    assert classify("TARGET_TOO_CLOSE_TO_CONDUCTOR") is ManeuverReasonCode.TARGET_TOO_CLOSE_TO_CONDUCTOR
    assert classify("A_CODE_FROM_VERSION_2") is ManeuverReasonCode.MANEUVER_FAILED
    assert classify("A_CODE_FROM_VERSION_2", refused=True) is ManeuverReasonCode.GOAL_REFUSED
    assert classify("") is None
    assert classify(None) is None


def test_custom_operation_result_round_trips_with_its_code():
    result = CustomOperationResult(
        success=False,
        status=6,
        error="cable_aware_fly_to_position rejected: the target is 1.8000 m from conductor 4",
        error_code=ManeuverReasonCode.TARGET_TOO_CLOSE_TO_CONDUCTOR.value,
        goal_refused=True,
    )
    assert CustomOperationResult.model_validate_json(result.model_dump_json()) == result
    # An older Runtime API's payload (no code) still validates.
    old = CustomOperationResult.model_validate({"success": False, "cancelled": False, "status": 6, "error": "x"})
    assert old.error_code == "" and old.goal_refused is False
