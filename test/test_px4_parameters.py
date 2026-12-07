from pathlib import Path

import pytest

import struct

from iii_drone_contracts.px4_parameters import (
    ADOPTED_HEADING,
    BASELINE_FILES,
    CHECKED_PROFILES,
    SAME_AIRCRAFT,
    BaselineError,
    Px4ParameterReading,
    Px4ParameterValue,
    append_rows,
    baseline_rows,
    describe,
    float32_text,
    format_value,
    load_baseline,
    mismatches,
    parameter_row,
    parse_baseline,
    set_values,
    snapshot_text,
)


def _f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]

SCRIPT = """# PX4 parameter baseline
# MAV ID\tCOMPONENT ID\tPARAM NAME\tVALUE\tTYPE
1\t1\tUXRCE_DDS_PRT\t8888\t6
1\t1\tUXRCE_DDS_DOM_ID\t42\t6

# A float32 parameter although its value is whole.
1\t1\tEKF2_EV_DELAY\t30.0\t9
1\t1\tEKF2_EVP_NOISE\t0.05\t9
"""


def test_a_baseline_is_a_qgroundcontrol_parameter_file_typed_as_px4_stores_it():
    parameters = parse_baseline(SCRIPT)
    assert parameters == {
        "UXRCE_DDS_PRT": 8888,
        "UXRCE_DDS_DOM_ID": 42,
        "EKF2_EV_DELAY": 30.0,
        "EKF2_EVP_NOISE": 0.05,
    }
    assert isinstance(parameters["EKF2_EV_DELAY"], float)
    assert isinstance(parameters["UXRCE_DDS_PRT"], int)


@pytest.mark.parametrize(
    "script",
    [
        "",
        "# only a comment\n",
        "1\t1\tA\t1\t6\n1\t1\tA\t2\t6\n",
        "1\t1\tA\t1\n",
        "1\t1\tA\tone\t6\n",
        "1\t1\tA\t1.5\t6\n",
        "1\t1\tA\t1\t2\n",
        "1\t1\tA_NAME_LONGER_THAN_16\t1\t6\n",
        "param set A 1\n",
    ],
)
def test_anything_but_typed_parameter_rows_is_refused(script):
    with pytest.raises(BaselineError):
        parse_baseline(script)


def test_the_dds_domain_follows_the_provisioned_stack_domain(tmp_path: Path):
    (tmp_path / BASELINE_FILES["opti_track"]).write_text(SCRIPT, encoding="utf-8")
    assert load_baseline("opti_track", tmp_path)["UXRCE_DDS_DOM_ID"] == 42
    assert load_baseline("opti_track", tmp_path, ros_domain_id=7)["UXRCE_DDS_DOM_ID"] == 7
    with pytest.raises(BaselineError):
        load_baseline("sim", tmp_path)
    with pytest.raises(BaselineError):
        load_baseline("real", tmp_path)


def test_values_compare_across_px4_int_and_float_storage():
    expected = {"EKF2_EV_DELAY": 30, "EKF2_EVP_NOISE": 0.05, "EKF2_EV_CTRL": 11, "SYS_HAS_GPS": 0}
    # PX4 stores EKF2_EV_DELAY as float32, and 0.05 is not exact in float32.
    actual = {"EKF2_EV_DELAY": 30.0, "EKF2_EVP_NOISE": 0.05000000074505806, "EKF2_EV_CTRL": 0}
    assert mismatches(expected, actual) == [
        {"name": "EKF2_EV_CTRL", "expected": 11, "actual": 0},
        {"name": "SYS_HAS_GPS", "expected": 0, "actual": None},
    ]
    assert describe(mismatches(expected, actual)) == (
        "EKF2_EV_CTRL is 0 (baseline 11), SYS_HAS_GPS is unreadable (baseline 0)"
    )


def test_only_profiles_that_fly_the_flight_controller_are_checked_at_boot():
    assert CHECKED_PROFILES == {"real", "opti_track"}
    assert BASELINE_FILES == {
        "real": "real.params",
        "opti_track": "opti_track.params",
        "hil": "hil.params",
    }


def test_real_and_opti_track_are_the_same_aircraft_and_hil_is_neither():
    assert SAME_AIRCRAFT == {"real": "opti_track", "opti_track": "real"}
    assert "hil" not in SAME_AIRCRAFT


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (_f32(0.8), "0.8"),
        (_f32(0.05), "0.05"),
        (_f32(7000.0), "7000.0"),
        (_f32(0.0), "0.0"),
        (_f32(-0.21), "-0.21"),
        (_f32(1e-06), "1e-06"),
        # Needs more than %.7g's seven digits to read back as the same float32.
        (_f32(-0.0034663435), "-0.0034663435"),
        (_f32(16777216.0), "16777216.0"),
        (0.8, "0.8"),
    ],
)
def test_floats_are_written_in_their_shortest_float32_readable_form(value, text):
    assert float32_text(value) == text
    assert _f32(float(text)) == _f32(value)


def test_values_are_formatted_for_the_rows_type_and_style():
    assert format_value(1950, "6") == "1950"
    assert format_value(1950.0, 6) == "1950"
    assert format_value(_f32(0.62), "9") == "0.62"
    # A whole float32 keeps its decimal, as the files write 7000.0 and 5.0.
    assert format_value(6500, "9") == "6500.0"
    # The row's own style: two decimals stay two decimals, no decimal stays none.
    assert format_value(_f32(0.7), "9", previous="0.80") == "0.70"
    assert format_value(_f32(0.725), "9", previous="0.80") == "0.725"
    assert format_value(25.0, "9", previous="30") == "25"
    assert format_value(_f32(25.5), "9", previous="30") == "25.5"
    assert format_value(_f32(4.0), "9", previous="4.2") == "4.0"
    with pytest.raises(BaselineError, match="INT32"):
        format_value(2.5, "6")
    with pytest.raises(BaselineError):
        format_value(1, "2")


FILE = (
    "# PX4 parameter baseline: test\n"
    "#\n"
    "# MAV ID\tCOMPONENT ID\tPARAM NAME\tVALUE\tTYPE\n"
    "\n"
    "# Hover thrust.\n"
    "1\t1\tMPC_THR_HOVER\t0.80\t9\n"
    "\n"
    "# Motors.\n"
    "1\t1\tPWM_MAIN_MAX1\t1980\t6\n"
    "1\t1\tBAT1_CAPACITY\t7000.0\t9\n"
)


def test_set_values_changes_only_the_value_field_of_existing_rows():
    rows = baseline_rows(FILE)
    assert [row.name for row in rows.values()] == ["MPC_THR_HOVER", "PWM_MAIN_MAX1", "BAT1_CAPACITY"]
    assert (rows["MPC_THR_HOVER"].text, rows["MPC_THR_HOVER"].kind) == ("0.80", "9")
    updated = set_values(FILE, {"PWM_MAIN_MAX1": "1950", "MPC_THR_HOVER": "0.62"})
    assert updated == FILE.replace("\t0.80\t", "\t0.62\t").replace("\t1980\t", "\t1950\t")
    # Comments, blank lines, order and the TYPE column are kept.
    assert updated.splitlines()[:5] == FILE.splitlines()[:5]
    assert parse_baseline(updated) == {
        "MPC_THR_HOVER": 0.62, "PWM_MAIN_MAX1": 1950, "BAT1_CAPACITY": 7000.0,
    }
    # CRLF line endings and a missing final newline survive.
    crlf = FILE.replace("\n", "\r\n").rstrip("\r\n")
    assert set_values(crlf, {"BAT1_CAPACITY": "6500.0"}) == crlf.replace("7000.0", "6500.0")
    with pytest.raises(BaselineError, match="not in the baseline: NO_SUCH"):
        set_values(FILE, {"NO_SUCH": "1"})


def test_rows_are_appended_under_one_heading_per_date():
    heading = ADOPTED_HEADING.format(date="2026-12-07")
    first = append_rows(FILE, [parameter_row("MOT_SLEW_MAX", "0.5", "9")], heading)
    assert first == FILE + "\n" + heading + "\n1\t1\tMOT_SLEW_MAX\t0.5\t9\n"
    # The same date reuses its section; the rows go after its last row.
    second = append_rows(first + "\n# Later.\n1\t1\tSYS_AUTOSTART\t4001\t6\n",
                         [parameter_row("THR_MDL_FAC", "0.3", "9")], heading)
    assert "MOT_SLEW_MAX\t0.5\t9\n1\t1\tTHR_MDL_FAC\t0.3\t9\n\n# Later." in second
    assert second.count(heading) == 1
    # Another date opens its own section.
    third = append_rows(first, [parameter_row("THR_MDL_FAC", "0.3", "9")],
                        ADOPTED_HEADING.format(date="2026-12-08"))
    assert third.endswith("0.5\t9\n\n# Adopted from the flight controller on 2026-12-08\n"
                          "1\t1\tTHR_MDL_FAC\t0.3\t9\n")
    parse_baseline(third)
    assert append_rows("1\t1\tA\t1\t6", [parameter_row("B", "2", "6")], heading) == (
        "1\t1\tA\t1\t6\n\n" + heading + "\n1\t1\tB\t2\t6\n"
    )
    with pytest.raises(BaselineError):
        parameter_row("NAME_LONGER_THAN_16", "1", "6")


def test_a_snapshot_is_a_sorted_typed_qgroundcontrol_file():
    text = snapshot_text(
        ["PX4 parameter snapshot: test, complete", "", "Read on 2026-12-07."],
        {"ZZ": 1, "AA": _f32(0.8), "MM": 7000.0},
    )
    assert text == (
        "# PX4 parameter snapshot: test, complete\n#\n# Read on 2026-12-07.\n#\n"
        "# QGroundControl parameter file (tab-separated; TYPE 6 = INT32, 9 = REAL32).\n"
        "#\n# MAV ID\tCOMPONENT ID\tPARAM NAME\tVALUE\tTYPE\n"
        "1\t1\tAA\t0.8\t9\n1\t1\tMM\t7000.0\t9\n1\t1\tZZ\t1\t6\n"
    )
    assert parse_baseline(text) == {"AA": 0.8, "MM": 7000.0, "ZZ": 1}


def test_a_reading_keeps_px4s_types_across_json():
    reading = Px4ParameterReading.model_validate({
        "profile": "real", "applicable": True, "read": True, "complete": False,
        "parameters": [
            {"name": "MPC_THR_HOVER", "type": 9, "value": 1},
            {"name": "PWM_MAIN_MAX1", "type": 6, "value": 1980.0},
        ],
        "missing": ["NO_SUCH"], "future_field": "ignored",
    })
    values = reading.values()
    assert values == {"MPC_THR_HOVER": 1.0, "PWM_MAIN_MAX1": 1980}
    assert isinstance(values["MPC_THR_HOVER"], float) and isinstance(values["PWM_MAIN_MAX1"], int)
    assert Px4ParameterValue.of("BAT1_CAPACITY", 7000.0).type == 9
    assert Px4ParameterValue.of("PWM_MAIN_MAX1", 1980).type == 6
    with pytest.raises(ValueError):
        Px4ParameterValue(name="A", type=6, value=2.5)
