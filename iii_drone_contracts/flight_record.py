"""Is a flight record complete and self-describing? (docs/flight-data.md "Verification").

ROS-free; reads one flight folder (on the runtime host or a pulled copy) and
reports each part as ``ok``, ``warn`` or ``fail``. ``iii flight-data verify``
and the report at the end of ``iii flight-data pull`` print it; a pre-flight
recording-health check can run the same checks on the open flight
(``open_flight=True`` judges only what must exist so far).

Parts:

- ``record``: ``flight.yaml`` readable, with id, profile and start;
- ``software``: the version that ran (``software`` in flight.yaml: the
  deployment stamp or the workspace's git state; a dirty tree is fine and
  named);
- ``parameters``: ``parameters/active.yaml`` with every managed parameter in
  force, its set, source file hash and revision; ``parameters/updates.jsonl``
  with one line per ``parameter_updated`` timeline event and no gap;
- ``PX4 parameters``: in the flight's ULog (PX4's logger writes every used
  parameter at the log start and each change while it logs); a flown flight
  whose log is not here yet is a warning;
- ``missions``: per ``mission_started``, ``missions/<catalog id>/mission.yaml``
  with the content hash the event names and every specification and behaviour
  tree file at its content address;
- ``resources``: ``resources.jsonl`` at about 1 Hz over the flight; throttling
  or under-voltage during the flight is a warning;
- ``logs``: ``logs/<process>/output.log`` for every process the flight saw run
  (``processes_running``, ``process_started`` and ``node_started`` events) and the journal copy;
- ``runtime``: how the processes ran: flight.yaml ``runtime`` (the system
  daemon's start, setup drift, environment and node log levels) and a
  ``processes.jsonl`` command line for every process the flight saw run. A
  daemon whose setup changed since it started, or Python debugger ports in
  its environment, is a warning: its processes ran an old setup or under a
  debugger (2026-12-11, the charger/gripper driver at 95 % of a core).

Recording health (the system daemon's pre-arm gate on ``real`` and
``opti_track``, and ``iii flight-data verify`` of the open flight):
``recording_health(state) -> list[str]``, the reasons the recording is not
healthy now: no open flight while III is booted, the recorder not running or
stopped at the disk floor, free disk below ``MIN_FREE_BYTES``, a required
topic (the manifest's ``required_topics``) silent for ``TOPIC_STALE_S`` or
not subscribed by the recorder.

API: ``verify_flight(path, *, open_flight=False, now=None) -> list[Check]``;
``Check(part, level, text)`` with ``.as_dict()``; ``worst(checks)``;
``read_timeline(path)``; ``ulog_parameter_count(path)``; the layout names
(``PARAMETERS_DIRECTORY`` ...) the system daemon writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import struct
from typing import Any, Iterable, Mapping, Sequence

FLIGHT_FILE = "flight.yaml"
TIMELINE_FILE = "timeline.jsonl"
PARAMETERS_DIRECTORY = "parameters"
ACTIVE_PARAMETERS_FILE = "active.yaml"
PARAMETER_UPDATES_FILE = "updates.jsonl"
MISSIONS_DIRECTORY = "missions"
MISSION_FILE = "mission.yaml"
RESOURCES_FILE = "resources.jsonl"
PROCESSES_FILE = "processes.jsonl"
LOGS_DIRECTORY = "logs"
JOURNAL_DIRECTORY = "journal"
OUTPUT_LOG = "output.log"
PX4_DIRECTORY = "px4"
DEFINITIONS_FILE = "rosbag_definitions.json"
_MCAP_MAGIC = b"\x89MCAP0\r\n"

OK, WARN, FAIL = "ok", "warn", "fail"
# The pre-arm recording gate (recording_health).
MIN_FREE_BYTES = 5_000_000_000
TOPIC_STALE_S = 3.0
_RANK = {OK: 0, WARN: 1, FAIL: 2}
# resources.jsonl: at least this share of the flight's seconds, no gap longer.
RESOURCE_COVERAGE = 0.8
RESOURCE_MAX_GAP_S = 10.0
# The first seconds of a flight may pass before the first sample.
RESOURCE_GRACE_S = 5.0
# Vcgencmd get_throttled bits: now (0-3) and since boot (16-19).
THROTTLE_BITS = {
    0: "under-voltage", 1: "frequency capped", 2: "throttled", 3: "soft temperature limit",
}


@dataclass(frozen=True)
class Check:
    part: str
    level: str
    text: str

    @property
    def ok(self) -> bool:
        return self.level == OK

    def as_dict(self) -> dict[str, str]:
        return {"part": self.part, "level": self.level, "text": self.text}


def worst(checks: Iterable[Check]) -> str:
    level = OK
    for check in checks:
        if _RANK[check.level] > _RANK[level]:
            level = check.level
    return level


def _yaml_load(text: str) -> Any:
    import yaml  # PyYAML: every user of this module has it (ROS, the CLI)

    return yaml.safe_load(text)


def _read_yaml(path: Path) -> Any:
    return _yaml_load(path.read_text(encoding="utf-8"))


def read_timeline(path: Path) -> list[dict[str, Any]]:
    events = []
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def read_jsonl(path: Path) -> tuple[list[dict[str, Any]], int]:
    """(entries, broken lines) of a JSON-lines file; a torn last line counts as broken."""
    entries, broken = [], 0
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [], 0
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except ValueError:
            broken += 1
            continue
        if isinstance(value, dict):
            entries.append(value)
    return entries, broken


def parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ulog_parameter_count(path: Path, *, limit_bytes: int = 64 << 20) -> int:
    """The parameters (``P`` messages) in a ULog's definitions section."""
    count = 0
    with Path(path).open("rb") as stream:
        header = stream.read(16)
        if len(header) < 16 or not header.startswith(b"ULog"):
            raise ValueError("not a ULog file")
        read = 16
        while read < limit_bytes:
            head = stream.read(3)
            if len(head) < 3:
                break
            size, kind = struct.unpack("<HB", head)
            if kind in (ord("A"), ord("D"), ord("L")):
                break  # the data section: the start's parameters are all read
            if kind == ord("P"):
                count += 1
            stream.seek(size, 1)
            read += 3 + size
    return count


def mcap_channel_schemas(path: Path) -> dict[str, tuple[str, bool]]:
    """``{topic: (type, has_definition)}`` from an MCAP file's summary section.

    A channel without a schema, or with an empty one, has no definition.
    Raises ``ValueError`` for a file without a readable summary.
    """
    with Path(path).open("rb") as stream:
        size = stream.seek(0, 2)
        if size < 8 + 29 + 8:
            raise ValueError("too short for MCAP")
        stream.seek(size - 8 - 29)
        footer = stream.read(29)
        if stream.read(8) != _MCAP_MAGIC or footer[0] != 0x02:
            raise ValueError("no MCAP footer (not finalized?)")
        summary_start, summary_offset_start = struct.unpack_from("<QQ", footer, 9)
        if summary_start == 0:
            raise ValueError("no MCAP summary section")
        end = summary_offset_start or (size - 8 - 29)
        stream.seek(summary_start)
        data = stream.read(end - summary_start)
    schemas: dict[int, tuple[str, bool]] = {}
    channels: dict[str, tuple[int, str]] = {}

    def text(at: int) -> tuple[str, int]:
        (length,) = struct.unpack_from("<I", data, at)
        return data[at + 4: at + 4 + length].decode("utf-8", "replace"), at + 4 + length

    position = 0
    while position + 9 <= len(data):
        opcode = data[position]
        (length,) = struct.unpack_from("<Q", data, position + 1)
        body = position + 9
        if opcode == 0x03:  # Schema: id, name, encoding, data
            (schema_id,) = struct.unpack_from("<H", data, body)
            name, at = text(body + 2)
            _, at = text(at)
            (data_length,) = struct.unpack_from("<I", data, at)
            schemas[schema_id] = (name, data_length > 0)
        elif opcode == 0x04:  # Channel: id, schema id, topic, ...
            _, schema_id = struct.unpack_from("<HH", data, body)
            topic, _ = text(body + 4)
            channels[topic] = (schema_id, "")
        position = body + length
    out = {}
    for topic, (schema_id, _) in channels.items():
        name, defined = schemas.get(schema_id, ("", False))
        out[topic] = (name, defined)
    return out


# ---------------------------------------------------------------- parts


def check_record(path: Path) -> tuple[dict[str, Any], list[Check]]:
    try:
        meta = _read_yaml(path / FLIGHT_FILE) or {}
    except (OSError, ValueError, Exception) as exc:  # yaml errors too
        return {}, [Check("record", FAIL, f"flight.yaml not readable: {exc}")]
    missing = [key for key in ("id", "profile", "started_at") if not meta.get(key)]
    if missing:
        return meta, [Check("record", FAIL, f"flight.yaml has no {', '.join(missing)}")]
    if meta.get("cut_off"):
        # Not flown and disarmed when switched off: nothing is missing; else cut off (an error).
        state = ("ended by power-off" if meta.get("cut_off_kind") == "ended_by_power_off"
                 else "cut off (repaired)" if meta.get("cut_off_repaired") else "cut off")
    else:
        state = "open" if not meta.get("ended_at") else f"closed ({meta.get('end_reason')})"
    return meta, [Check("record", OK, f"{meta['profile']} flight {meta['id']}, {state}")]


def check_software(meta: Mapping[str, Any]) -> list[Check]:
    software = meta.get("software")
    if not isinstance(software, Mapping):
        return [Check("software", FAIL, "no software version recorded (flight.yaml has no 'software')")]
    source = software.get("source")
    summary = software.get("summary") or "unknown"
    if source in (None, "none", "unknown"):
        return [Check("software", FAIL, f"software version unknown: {summary}")]
    text = f"{summary} ({source})"
    build = software.get("build")
    if isinstance(build, Mapping) and build.get("summary"):
        text += f"; install built from {build['summary']}"
    return [Check("software", OK, text)]


def check_parameters(path: Path, events: Sequence[Mapping[str, Any]], *, open_flight: bool) -> list[Check]:
    checks: list[Check] = []
    active_path = path / PARAMETERS_DIRECTORY / ACTIVE_PARAMETERS_FILE
    if not active_path.is_file():
        level = WARN if open_flight else FAIL
        checks.append(Check("parameters", level, "no parameters/active.yaml: the active parameter set was not "
                                                  "recorded (configuration server not running?)"))
    else:
        try:
            active = _read_yaml(active_path) or {}
        except Exception as exc:
            active = None
            checks.append(Check("parameters", FAIL, f"parameters/active.yaml not readable: {exc}"))
        if isinstance(active, Mapping):
            values = active.get("values") or {}
            problems = []
            if not values:
                problems.append("no values")
            elif active.get("parameter_count") not in (None, len(values)):
                problems.append(f"{len(values)} values of {active.get('parameter_count')}")
            for key in ("parameter_set", "source_file_sha256", "revision"):
                if active.get(key) in (None, ""):
                    problems.append(f"no {key}")
            pending = active.get("pending_boot_values") or {}
            text = (f"{len(values)} parameters of set {active.get('parameter_set')} (revision "
                    f"{active.get('revision')})")
            if pending:
                text += f"; {len(pending)} boot-only value(s) pending a restart: {', '.join(sorted(pending)[:4])}"
            checks.append(Check("parameters", FAIL if problems else OK,
                                text + ("; " + ", ".join(problems) if problems else "")))
    updates_path = path / PARAMETERS_DIRECTORY / PARAMETER_UPDATES_FILE
    updates, broken = read_jsonl(updates_path)
    changes = [entry for entry in updates if entry.get("kind") not in ("gap", "active_set")]
    gaps = [entry for entry in updates if entry.get("kind") == "gap"]
    timeline_updates = [event for event in events if event.get("event") == "parameter_updated"]
    problems = []
    if broken:
        problems.append(f"{broken} unreadable line(s)")
    if gaps:
        problems.append(f"{len(gaps)} gap(s) in the configuration server's record (updates missed)")
    if len(timeline_updates) != len(changes):
        problems.append(f"{len(changes)} update line(s) for {len(timeline_updates)} parameter_updated event(s)")
    count = sum(len(entry.get("changes") or []) for entry in changes)
    text = (f"{len(changes)} update(s), {count} parameter change(s) during the flight" if changes
            else "no parameter updates during the flight")
    checks.append(Check("parameter updates", WARN if problems else OK,
                        text + ("; " + "; ".join(problems) if problems else "")))
    return checks


def check_px4_parameters(path: Path, meta: Mapping[str, Any]) -> list[Check]:
    flown = bool(meta.get("flown")) or int(meta.get("takeoffs") or 0) > 0
    logs = [entry for entry in meta.get("px4_logs") or [] if isinstance(entry, Mapping)]
    here = sorted((path / PX4_DIRECTORY).glob("*.ulg"))
    if not here:
        if not flown:
            return [Check("PX4 parameters", OK, "not flown: no PX4 log")]
        states = ", ".join(sorted({str(entry.get("state")) for entry in logs})) or "none listed"
        return [Check("PX4 parameters", WARN, f"in the flight's PX4 log, not here yet ({states}); "
                                              "'iii flight-data pull' downloads it")]
    out = []
    for log in here:
        try:
            count = ulog_parameter_count(log)
        except (OSError, ValueError) as exc:
            out.append(Check("PX4 parameters", FAIL, f"{log.name}: {exc}"))
            continue
        if count == 0:
            out.append(Check("PX4 parameters", FAIL, f"{log.name} holds no parameters"))
        else:
            out.append(Check("PX4 parameters", OK, f"{count} parameters at the start of {log.name}, "
                                                   "changes while it logged"))
    return out


def check_missions(path: Path, events: Sequence[Mapping[str, Any]]) -> list[Check]:
    started = [event for event in events if event.get("event") == "mission_started"]
    if not started:
        return [Check("missions", OK, "no mission run")]
    checks = []
    seen: set[tuple[str, str]] = set()
    for event in started:
        mission_id = str(event.get("mission_id") or "")
        entry_hash = str(event.get("entry_hash") or "")
        if (mission_id, entry_hash) in seen:
            continue
        seen.add((mission_id, entry_hash))
        if not entry_hash:
            checks.append(Check("missions", FAIL, f"{mission_id}: mission_started names no content hash"))
            continue
        folder = mission_folder(path, mission_id, entry_hash)
        try:
            mission = _read_yaml(folder / MISSION_FILE) or {}
        except Exception:
            checks.append(Check("missions", FAIL, f"{mission_id}: no {folder.relative_to(path)}/{MISSION_FILE} "
                                                  "(the mission's content was not copied)"))
            continue
        problems = []
        if mission.get("entry_hash") != entry_hash:
            problems.append(f"content hash {mission.get('entry_hash')} differs from the run's {entry_hash}")
        assets = mission.get("assets") or []
        if not any(asset.get("kind") == "mission_specification" for asset in assets):
            problems.append("no specification")
        if not any(asset.get("kind") == "behavior_tree" for asset in assets):
            problems.append("no behaviour tree")
        for asset in assets:
            file = folder / str(asset.get("file") or "")
            if not file.is_file():
                problems.append(f"{asset.get('file')} missing")
            elif "sha256:" + sha256_file(file) != asset.get("asset_id"):
                problems.append(f"{asset.get('file')} differs from its content address")
        text = f"{mission_id} {entry_hash[:19]}: {len(assets)} file(s)"
        checks.append(Check("missions", FAIL if problems else OK, text + ("; " + "; ".join(problems) if problems else "")))
    return checks


def mission_folder(path: Path, mission_id: str, entry_hash: str) -> Path:
    """``missions/<catalog id>``; ``<catalog id>@<hash>`` for other content of the same id in one flight."""
    base = path / MISSIONS_DIRECTORY / mission_id
    try:
        mission = _read_yaml(base / MISSION_FILE) or {}
    except Exception:
        return base
    if mission.get("entry_hash") in (None, entry_hash):
        return base
    return path / MISSIONS_DIRECTORY / f"{mission_id}@{entry_hash.removeprefix('sha256:')[:12]}"


def _bits(value: Any) -> int:
    try:
        return int(str(value), 16) if isinstance(value, str) else int(value)
    except (TypeError, ValueError):
        return 0


def throttle_flags(value: Any) -> list[str]:
    """The conditions that occurred since boot in a ``get_throttled`` value."""
    try:
        bits = int(str(value), 16) if isinstance(value, str) else int(value)
    except (TypeError, ValueError):
        return []
    return [name for bit, name in THROTTLE_BITS.items() if bits & (1 << bit)]


def check_resources(path: Path, meta: Mapping[str, Any], *, open_flight: bool, now: datetime | None) -> list[Check]:
    samples, broken = read_jsonl(path / RESOURCES_FILE)
    if not samples:
        return [Check("resources", WARN if open_flight else FAIL, "no resources.jsonl: no Pi resource telemetry")]
    start = parse_time(meta.get("started_at"))
    end = parse_time(meta.get("ended_at")) or (now if open_flight else None)
    times = sorted(t.timestamp() for t in (parse_time(sample.get("t")) for sample in samples) if t is not None)
    if end is None and times:
        end = datetime.fromtimestamp(times[-1], timezone.utc)
    problems, notes = [], []
    if start is not None and end is not None and not meta.get("clock_corrected_seconds"):
        seconds = max(0.0, (end - start).total_seconds() - RESOURCE_GRACE_S)
        if seconds > 0 and len(times) < RESOURCE_COVERAGE * seconds:
            problems.append(f"{len(times)} samples over {seconds:.0f} s")
    gaps = [b - a for a, b in zip(times, times[1:])]
    if gaps and max(gaps) > RESOURCE_MAX_GAP_S:
        problems.append(f"a gap of {max(gaps):.0f} s")
    if broken:
        problems.append(f"{broken} unreadable line(s)")
    cpu = [float(s["cpu"]["total"]) for s in samples if isinstance(s.get("cpu"), Mapping) and s["cpu"].get("total") is not None]
    temps = [float(s["temp_c"]) for s in samples if s.get("temp_c") is not None]
    monitor = [float(s["monitor_ms"]) for s in samples if s.get("monitor_ms") is not None]
    if cpu:
        notes.append(f"CPU mean {sum(cpu) / len(cpu):.0f} %, max {max(cpu):.0f} %")
    if temps:
        notes.append(f"max {max(temps):.1f} °C")
    if monitor:
        notes.append(f"monitor {sum(monitor) / len(monitor):.1f} ms per sample")
    # throttled_now: the current bits each second; throttled: vcgencmd's
    # value, whose sticky bits (since boot) catch what fell between samples.
    flags = {flag for s in samples for key in ("throttled_now", "throttled")
             for flag in throttle_flags(s.get(key)) if s.get(key)}
    sticky = [_bits(s.get("throttled")) >> 16 for s in samples if s.get("throttled") is not None]
    if sticky:
        flags |= set(throttle_flags(sticky[-1] & ~sticky[0]))
    if flags:
        problems.append("during the flight: " + ", ".join(sorted(flags)))
    text = f"{len(samples)} samples" + (", " + ", ".join(notes) if notes else "")
    level = OK
    if problems:
        level = WARN
    return [Check("resources", level, text + ("; " + "; ".join(problems) if problems else ""))]


def expected_processes(events: Sequence[Mapping[str, Any]]) -> list[str]:
    names: dict[str, None] = {}
    for event in events:
        if event.get("event") == "processes_running":
            for process in event.get("processes") or []:
                name = process.get("name") if isinstance(process, Mapping) else process
                if name:
                    names[str(name)] = None
        elif event.get("event") in ("node_started", "process_started") and event.get("node"):
            names[str(event["node"])] = None
    return list(names)


def check_logs(path: Path, meta: Mapping[str, Any], events: Sequence[Mapping[str, Any]]) -> list[Check]:
    logs = path / LOGS_DIRECTORY
    have = {p.parent.name for p in logs.glob(f"*/{OUTPUT_LOG}") if p.stat().st_size > 0} if logs.is_dir() else set()
    have.discard(JOURNAL_DIRECTORY)
    expected = expected_processes(events)
    checks = []
    if not any(event.get("event") == "processes_running" for event in events):
        checks.append(Check("logs", WARN, f"{len(have)} process log(s); the flight names no processes_running "
                                          "(recorded by an older daemon)"))
    else:
        missing = [name for name in expected if name not in have]
        if missing:
            checks.append(Check("logs", FAIL, f"no output.log for {', '.join(missing)} "
                                              f"({len(expected) - len(missing)}/{len(expected)} processes)"))
        else:
            checks.append(Check("logs", OK, f"{len(expected)}/{len(expected)} processes' output"))
    journal = sorted(p.name for p in (logs / JOURNAL_DIRECTORY).glob("*.log")) if (logs / JOURNAL_DIRECTORY).is_dir() else []
    if journal:
        checks.append(Check("journal", OK, ", ".join(journal)))
    elif meta.get("profile") != "sim":
        checks.append(Check("journal", WARN, "no journal copy (logs/journal)"))
    return checks


def check_runtime(path: Path, meta: Mapping[str, Any], events: Sequence[Mapping[str, Any]], *,
                  open_flight: bool) -> list[Check]:
    """How the flight's processes ran: the daemon's setup and environment, every process's command line."""
    runtime = meta.get("runtime")
    if not isinstance(runtime, Mapping):
        return [Check("runtime", WARN, "no runtime recorded (flight.yaml has no 'runtime': an older daemon); "
                                       "the processes' environment and command lines are unknown")]
    problems: list[str] = []
    parts: list[str] = []
    daemon = runtime.get("daemon") if isinstance(runtime.get("daemon"), Mapping) else {}
    if daemon.get("started_at"):
        parts.append(f"system daemon started {daemon['started_at']}")
    drift = runtime.get("setup_drift") if isinstance(runtime.get("setup_drift"), Mapping) else {}
    state = drift.get("state")
    if state == "changed":
        problems.append(f"the system daemon's setup changed since it started ({drift.get('detail') or 'changed'}): "
                        "its processes may have run an old environment or code")
    elif state:
        parts.append(f"setup {state}")
    if runtime.get("debug_ports"):
        problems.append(f"Python debugger ports in the environment ({', '.join(runtime['debug_ports'])}): "
                        "the Python nodes may have run under a debugger")
    levels = runtime.get("log_levels") if isinstance(runtime.get("log_levels"), Mapping) else {}
    default = runtime.get("log_level_default") or "info"
    raised = sorted(f"{node} {level}" for node, level in levels.items() if level != default)
    parts.append(f"log levels {default}" + (f" ({', '.join(raised)})" if raised else ""))
    if not open_flight:
        lines, torn = read_jsonl(path / PROCESSES_FILE)
        seen = {str(line.get("name")) for line in lines if isinstance(line, Mapping) and line.get("argv")}
        expected = expected_processes(events)
        missing = [name for name in expected if name not in seen]
        if missing:
            problems.append(f"no command line for {', '.join(missing[:6])}" + (" ..." if len(missing) > 6 else "")
                            + f" ({len(expected) - len(missing)}/{len(expected)} processes)")
        else:
            parts.append(f"{len(expected)}/{len(expected)} processes' command lines")
        if torn:
            problems.append(f"{torn} unreadable line(s) in {PROCESSES_FILE}")
    text = "; ".join(parts)
    return [Check("runtime", WARN if problems else OK, text + ("; " + "; ".join(problems) if problems else ""))]


def check_bag_definitions(path: Path, *, open_flight: bool) -> list[Check]:
    """Every recorded topic decodes offline: a definition in the MCAP or in rosbag_definitions.json."""
    files = sorted(path.glob("rosbag*/*.mcap"))
    if not files:
        return [] if open_flight else [Check("bag definitions", WARN, "no MCAP file")]
    try:
        side = (json.loads((path / DEFINITIONS_FILE).read_text(encoding="utf-8")).get("types") or {})
    except (OSError, ValueError, AttributeError):
        side = {}
    undefined: dict[str, str] = {}
    unreadable = []
    types = set()
    for file in files:
        try:
            channels = mcap_channel_schemas(file)
        except (OSError, ValueError, struct.error) as exc:
            unreadable.append(f"{file.parent.name}/{file.name}: {exc}")
            continue
        for topic, (type_name, defined) in channels.items():
            types.add(type_name)
            if not defined:
                undefined[topic] = type_name
    covered = {topic: name for topic, name in undefined.items() if name and side.get(name)}
    missing = sorted(topic for topic in undefined if topic not in covered)
    problems = []
    if missing:
        problems.append(f"{len(missing)} topic(s) without a message definition: {', '.join(missing[:4])}"
                        + (" ..." if len(missing) > 4 else ""))
    if unreadable and not open_flight:
        problems.append("; ".join(unreadable))
    text = f"{len(types)} types"
    if covered:
        text += f", {len(covered)} topic(s) defined only in {DEFINITIONS_FILE}"
    if missing:
        return [Check("bag definitions", FAIL, text + "; " + "; ".join(problems))]
    return [Check("bag definitions", WARN if problems else OK, text + ("; " + "; ".join(problems) if problems else
                                                                       ": every topic decodes offline"))]


def recording_health(state: Mapping[str, Any]) -> list[str]:
    """Why the recording is not healthy now (empty: healthy).

    ``state``: ``booted`` (bool), ``flight`` (the open flight or None),
    ``recording`` (``active``, ``blocked``, ``error``, ``subscribed``: the
    topics the recorder subscribed, or None when unknown), ``free_bytes``,
    ``min_free_bytes`` (default ``MIN_FREE_BYTES``), ``required_topics``
    (``{topic: seconds since its last message or None}``), ``topic_stale_s``.
    """
    reasons: list[str] = []
    if not state.get("booted"):
        return reasons
    if not state.get("flight"):
        reasons.append("no open flight record")
    recording = state.get("recording") or {}
    if recording.get("blocked"):
        reasons.append(str(recording.get("error") or "recording stopped at the disk floor"))
    elif not recording.get("active"):
        reasons.append("the rosbag recorder is not running" + (f" ({recording['error']})" if recording.get("error") else ""))
    free = state.get("free_bytes")
    minimum = int(state.get("min_free_bytes") or MIN_FREE_BYTES)
    if isinstance(free, (int, float)) and free < minimum:
        reasons.append(f"{free / 1e9:.1f} GB free for flight data, below {minimum / 1e9:.1f} GB")
    stale = float(state.get("topic_stale_s") or TOPIC_STALE_S)
    subscribed = recording.get("subscribed")
    for topic, age in sorted((state.get("required_topics") or {}).items()):
        if age is None:
            reasons.append(f"no message on {topic}")
        elif age > stale:
            reasons.append(f"no message on {topic} for {age:.0f} s")
        elif recording.get("active") and subscribed is not None and topic not in subscribed:
            reasons.append(f"the recorder has not subscribed to {topic}")
    return reasons


def verify_flight(path: Path | str, *, open_flight: bool = False, now: datetime | None = None) -> list[Check]:
    path = Path(path)
    meta, checks = check_record(path)
    if not meta:
        return checks
    open_flight = open_flight or (not meta.get("ended_at") and not meta.get("cut_off"))
    events = read_timeline(path / TIMELINE_FILE)
    checks += check_software(meta)
    checks += check_parameters(path, events, open_flight=open_flight)
    if not open_flight:
        checks += check_px4_parameters(path, meta)
    checks += check_bag_definitions(path, open_flight=open_flight)
    checks += check_missions(path, events)
    checks += check_resources(path, meta, open_flight=open_flight, now=now or datetime.now(timezone.utc))
    checks += check_logs(path, meta, events)
    checks += check_runtime(path, meta, events, open_flight=open_flight)
    return checks
