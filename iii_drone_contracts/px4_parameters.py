"""PX4 parameter baselines per runtime profile.

The baseline of a profile is the set of PX4 parameters the III stack relies on
there. Each lives standalone in ``deployment/px4/parameters/<profile>.params``,
a QGroundControl parameter file: tab-separated ``MAV ID, COMPONENT ID, PARAM
NAME, VALUE, TYPE`` rows and ``#`` comment lines. `iii px4 param-baseline`
applies it, and the Pi checks it before every system boot and start.
`iii px4 param-baseline --adopt` takes the flight controller's values into
it, changing only the value field of existing rows.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import re
import struct
from typing import Literal, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field, model_validator

Number = int | float

# Runtime profile -> parameter file. The HIL baseline is for the physical
# flight controller, which HIL keeps connected but does not fly.
BASELINE_FILES: Mapping[str, str] = {
    "hil": "hil.params",
    "opti_track": "opti_track.params",
    "real": "real.params",
}
# Where the files live in the workspace, on the ground computer and on the Pi.
BASELINE_DIRECTORY = "deployment/px4/parameters"
# Complete parameter records of the flight controller (references, never applied).
SNAPSHOT_DIRECTORY = "deployment/px4/snapshots"
# real and opti_track configure the same aircraft: a parameter both hold with
# the same value is adopted into both. hil shares nothing with them.
SAME_AIRCRAFT: Mapping[str, str] = {"real": "opti_track", "opti_track": "real"}
# The comment above rows `--adopt --add` appends; one section per UTC date.
ADOPTED_HEADING = "# Adopted from the flight controller on {date}"
# Profiles whose flying PX4 is the physical flight controller: the Pi checks
# their baseline before every system boot and start.
CHECKED_PROFILES = frozenset({"real", "opti_track"})
# Follows the stack's ROS domain provisioned on the Pi, not the file's value.
STACK_DOMAIN_PARAMETER = "UXRCE_DDS_DOM_ID"
APPLY_COMMAND = "iii px4 param-baseline --profile {profile}"
# MAVLink parameter types PX4 uses.
_INT32 = "6"
_REAL32 = "9"
MAV_PARAM_TYPE_INT32 = 6
MAV_PARAM_TYPE_REAL32 = 9
_TYPE_NAMES = {_INT32: "INT32", _REAL32: "REAL32"}
_FILE_HEADER = (
    "#",
    "# QGroundControl parameter file (tab-separated; TYPE 6 = INT32, 9 = REAL32).",
    "#",
    "# MAV ID\tCOMPONENT ID\tPARAM NAME\tVALUE\tTYPE",
)
# A plain decimal as written in the files: 1980, 0.80, 7000.0.
_PLAIN_DECIMAL = re.compile(r"-?\d+(?:\.(\d*))?")


class BaselineError(ValueError):
    """A baseline file is missing or is not a QGroundControl parameter file."""


@dataclass(frozen=True)
class BaselineRow:
    """One parameter row: its value typed as PX4 stores it, and as written."""

    name: str
    value: Number
    # The VALUE field as the file writes it, and the TYPE column ("6" or "9").
    text: str
    kind: str


def _is_row(line: str) -> bool:
    return bool(line.strip()) and not line.lstrip().startswith("#")


def _row(line: str) -> BaselineRow:
    fields = line.split("\t")
    if len(fields) != 5:
        raise BaselineError(
            f"not a `MAV ID, COMPONENT ID, NAME, VALUE, TYPE` row: {line!r}"
        )
    name, value, kind = fields[2].strip(), fields[3].strip(), fields[4].strip()
    if not name or len(name) > 16:
        raise BaselineError(f"invalid PX4 parameter name {name!r}")
    try:
        if kind == _INT32:
            typed: Number = int(value, 10)
        elif kind == _REAL32:
            typed = float(value)
        else:
            raise BaselineError(f"{name} has the unsupported type {kind!r}")
    except ValueError:
        raise BaselineError(f"{name} has the invalid value {value!r}") from None
    return BaselineRow(name, typed, value, kind)


def baseline_rows(text: str) -> dict[str, BaselineRow]:
    """The parameter rows of a baseline file, in file order."""

    rows: dict[str, BaselineRow] = {}
    for line in text.splitlines():
        if not _is_row(line):
            continue
        row = _row(line)
        if row.name in rows:
            raise BaselineError(f"{row.name} is set twice")
        rows[row.name] = row
    if not rows:
        raise BaselineError("the baseline holds no parameter")
    return rows


def parse_baseline(text: str) -> dict[str, Number]:
    """The parameters of a baseline file, typed as PX4 stores them."""

    return {name: row.value for name, row in baseline_rows(text).items()}


def load_baseline(
    profile: str, directory: Path, *, ros_domain_id: int | None = None
) -> dict[str, Number]:
    """The baseline of a profile, with the DDS domain the stack actually uses."""

    try:
        path = Path(directory) / BASELINE_FILES[profile]
    except KeyError:
        raise BaselineError(f"profile {profile!r} has no PX4 parameter baseline") from None
    try:
        parameters = parse_baseline(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise BaselineError(f"cannot read the PX4 baseline {path}: {exc.strerror}") from None
    if ros_domain_id is not None and STACK_DOMAIN_PARAMETER in parameters:
        parameters[STACK_DOMAIN_PARAMETER] = int(ros_domain_id)
    return parameters


def values_match(expected: Number, actual: Number | None) -> bool:
    """PX4 stores int32 and float32; compare within float32 resolution."""

    if actual is None:
        return False
    return math.isclose(float(expected), float(actual), rel_tol=1e-6, abs_tol=1e-6)


def _float32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


def float32_text(value: float) -> str:
    """The shortest decimal that reads back as the same float32.

    A float32 such as 0.8 arrives as 0.800000011920929; this gives ``0.8``
    (``%.7g`` and fewer digits where they suffice, up to the nine a float32
    can need). Whole values keep one decimal (``7000.0``), small ones are
    written as Python writes them (``1e-06``), as in the snapshots.
    """

    try:
        single = _float32(float(value))
    except OverflowError:
        return repr(float(value))
    if math.isfinite(single):
        for digits in range(1, 10):
            text = f"{single:.{digits}g}"
            if _float32(float(text)) == single:
                return repr(float(text))
    return repr(single)


def _readable(value: Number | None) -> Number | None:
    # A float32 such as 0.1 arrives as 0.10000000149011612.
    return float(float32_text(value)) if isinstance(value, float) else value


def parameter_kind(value: Number) -> str:
    """The TYPE column for a value read from PX4: 6 for int32, 9 for float32."""

    return _REAL32 if isinstance(value, float) else _INT32


def type_name(kind: str | int) -> str:
    return _TYPE_NAMES.get(str(kind), str(kind))


def format_value(value: Number, kind: str | int, previous: str | None = None) -> str:
    """The VALUE field for a value read from PX4, in a row of the given TYPE.

    Integers are written as integers (``1980``), floats in their shortest
    float32-readable form (``0.8``, ``7000.0``). ``previous`` is the row's
    current VALUE field: its style is kept where the new value allows it, so
    ``0.80`` becomes ``0.70``, not ``0.7``.
    """

    kind = str(kind)
    if kind == _INT32:
        if isinstance(value, float) and not value.is_integer():
            raise BaselineError(
                f"{value!r} is not an integer, but the row's TYPE is 6 (INT32)"
            )
        return str(int(value))
    if kind != _REAL32:
        raise BaselineError(f"unsupported parameter type {kind!r}")
    text = float32_text(float(value))
    if previous is None:
        return text
    old = _PLAIN_DECIMAL.fullmatch(previous.strip())
    new = re.fullmatch(r"(-?\d+)\.(\d+)", text)
    if old is None or new is None:
        return text
    decimals = old.group(1)
    if decimals is None:
        # Written without a decimal point (30): keep it so for whole values.
        return new.group(1) if new.group(2) == "0" else text
    if len(decimals) > len(new.group(2)):
        return text + "0" * (len(decimals) - len(new.group(2)))
    return text


def _split_ending(line: str) -> tuple[str, str]:
    content = line.rstrip("\r\n")
    return content, line[len(content):]


def set_values(text: str, values: Mapping[str, str]) -> str:
    """The file with the VALUE field of the named rows replaced.

    ``values`` maps parameter names to VALUE fields (see ``format_value``).
    Every comment, blank line, the row order, the other columns and the line
    endings stay as they are.
    """

    remaining = dict(values)
    lines: list[str] = []
    for line in text.splitlines(keepends=True):
        content, ending = _split_ending(line)
        if _is_row(content):
            name = _row(content).name
            if name in remaining:
                fields = content.split("\t")
                old = fields[3].strip()
                fields[3] = fields[3].replace(old, remaining.pop(name), 1) if old else remaining.pop(name)
                content = "\t".join(fields)
        lines.append(content + ending)
    if remaining:
        raise BaselineError(f"not in the baseline: {', '.join(sorted(remaining))}")
    return "".join(lines)


def parameter_row(name: str, text: str, kind: str | int) -> str:
    """A row as QGroundControl writes it: system 1, autopilot component 1."""

    if not re.fullmatch(r"[A-Za-z0-9_]{1,16}", name):
        raise BaselineError(f"invalid PX4 parameter name {name!r}")
    return f"1\t1\t{name}\t{text}\t{kind}"


def append_rows(text: str, rows: Sequence[str], heading: str) -> str:
    """The file with rows appended under a comment heading.

    An existing section with the same heading is reused: the rows go after
    its last line (the section ends at the next blank line). Otherwise the
    heading and the rows are appended after a blank line.
    """

    if not rows:
        return text
    lines = text.splitlines(keepends=True)
    block = [row + "\n" for row in rows]
    start = next(
        (index for index, line in enumerate(lines) if line.strip() == heading.strip()), None
    )
    if start is None:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        if lines and lines[-1].strip():
            lines.append("\n")
        return "".join(lines + [heading.rstrip() + "\n"] + block)
    end = start + 1
    while end < len(lines) and lines[end].strip():
        end += 1
    if not lines[end - 1].endswith("\n"):
        lines[end - 1] += "\n"
    return "".join(lines[:end] + block + lines[end:])


def snapshot_text(description: Sequence[str], parameters: Mapping[str, Number]) -> str:
    """A complete parameter record as in ``deployment/px4/snapshots``.

    ``description`` are the header's comment lines without their ``#``; the
    rows follow sorted by name, each with the type PX4 stores it as.
    """

    lines = [f"# {line}".rstrip() for line in description]
    lines += _FILE_HEADER
    for name in sorted(parameters):
        value = parameters[name]
        kind = parameter_kind(value)
        lines.append(parameter_row(name, format_value(value, kind), kind))
    return "\n".join(lines) + "\n"


def mismatches(
    expected: Mapping[str, Number], actual: Mapping[str, Number | None]
) -> list[dict[str, Number | str | None]]:
    """Baseline parameters whose value on the flight controller differs."""

    return [
        {"name": name, "expected": value, "actual": _readable(actual.get(name))}
        for name, value in expected.items()
        if not values_match(value, actual.get(name))
    ]


def describe(differences: list[dict[str, Number | str | None]]) -> str:
    return ", ".join(
        f"{item['name']} is {'unreadable' if item['actual'] is None else item['actual']}"
        f" (baseline {item['expected']})"
        for item in differences
    )


class Px4ParameterValue(BaseModel):
    """One flight controller parameter as PX4 stores it.

    ``type`` is the MAVLink parameter type, as in the files' TYPE column:
    6 (INT32) or 9 (REAL32).
    """

    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=16)
    type: Literal[6, 9]
    value: int | float

    @model_validator(mode="after")
    def _typed_as_px4_stores_it(self) -> "Px4ParameterValue":
        # JSON may carry a whole float32 as 30 and an int32 as 30.0.
        if self.type == MAV_PARAM_TYPE_REAL32:
            self.value = float(self.value)
        elif isinstance(self.value, float):
            if not self.value.is_integer():
                raise ValueError(f"{self.name} is an INT32 but has the value {self.value}")
            self.value = int(self.value)
        return self

    @classmethod
    def of(cls, name: str, value: Number) -> "Px4ParameterValue":
        return cls(name=name, type=int(parameter_kind(value)), value=value)


class Px4ParameterReading(BaseModel):
    """The flight controller's parameters, read through the Pi's PX4 link.

    ``GET /cli/px4/parameters`` (``iii px4 param-baseline --adopt``) only
    reads: nothing is written to the flight controller. With names it reads
    those (``missing`` lists the ones PX4 did not return); without, every
    parameter PX4 lists (``complete``). ``applicable`` is whether the Pi's
    PX4 is the profile's physical flight controller (not a simulated PX4).
    ``read`` is False, with ``detail``, when the PX4 link cannot be used.
    """

    model_config = ConfigDict(extra="ignore")

    profile: str
    applicable: bool
    read: bool
    complete: bool = False
    parameters: list[Px4ParameterValue] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    detail: str | None = None

    def values(self) -> dict[str, Number]:
        return {item.name: item.value for item in self.parameters}
