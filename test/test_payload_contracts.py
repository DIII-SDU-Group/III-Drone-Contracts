"""The gripper commands' parameters (GripperCommandParameters)."""

import pytest
from pydantic import ValidationError

from iii_drone_contracts import CommandRequest, GripperCommandParameters


def test_the_operator_override_is_off_unless_a_client_sets_it():
    assert GripperCommandParameters().operator_override is False
    assert GripperCommandParameters.model_validate({}).operator_override is False
    request = CommandRequest(request_id="r", command_id="payload.gripper.open", parameters={"operator_override": True})
    assert GripperCommandParameters.model_validate(request.parameters).operator_override is True


@pytest.mark.parametrize("value", ["true", "yes", 1, None])
def test_the_operator_override_is_a_real_boolean(value):
    with pytest.raises(ValidationError):
        GripperCommandParameters.model_validate({"operator_override": value})


def test_unknown_gripper_parameters_are_rejected():
    with pytest.raises(ValidationError):
        GripperCommandParameters.model_validate({"bench": True})
