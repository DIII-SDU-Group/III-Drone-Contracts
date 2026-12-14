"""The workspace version a flight names, and the record verifier's parts."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from iii_drone_contracts import flight_record as fr
from iii_drone_contracts.software_version import merge_stamp, summary, workspace_version


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                   check=True, capture_output=True)


def test_workspace_version_names_commit_dirty_paths_and_a_content_hash(tmp_path):
    (tmp_path / "deps").mkdir()
    (tmp_path / "deps" / "submodule-lock.txt").write_text("# lock\n")
    (tmp_path / "a.txt").write_text("one\n")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "c")
    clean = workspace_version(tmp_path)
    assert clean["available"] and len(clean["commit"]) == 40
    assert clean["dirty"] is False and clean["diff_sha256"] is None and clean["lock_sha256"]
    (tmp_path / "a.txt").write_text("two\n")
    (tmp_path / "new.txt").write_text("n\n")
    first = workspace_version(tmp_path)
    assert first["dirty_paths"] == ["a.txt", "new.txt"] and first["describe"].endswith("-dirty")
    (tmp_path / "a.txt").write_text("three\n")
    second = workspace_version(tmp_path)
    # Two dirty trees with the same paths are told apart by their content.
    assert second["diff_sha256"] != first["diff_sha256"]
    assert "2 dirty paths" in summary(second)


def test_workspace_version_counts_tracked_changes_and_untracked_files_outside_ignored_trees(tmp_path):
    (tmp_path / ".gitignore").write_text("rosbags/\ncc_ws/src/\n")
    (tmp_path / "a.txt").write_text("one\n")
    (tmp_path / "gone.txt").write_text("x\n")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "c")
    for ignored in ("rosbags/flight/bag_0.mcap", "cc_ws/src/repo/a.cpp"):
        (tmp_path / ignored).parent.mkdir(parents=True)
        (tmp_path / ignored).write_text("local\n")
    assert workspace_version(tmp_path)["dirty"] is False

    (tmp_path / "a.txt").write_text("two\n")
    (tmp_path / "gone.txt").unlink()
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "new.md").write_text("n\n")
    version = workspace_version(tmp_path)
    assert version["dirty_paths"] == ["a.txt", "gone.txt", "notes/new.md"]
    # Ignored content neither counts nor changes the content hash.
    (tmp_path / "rosbags" / "flight" / "bag_0.mcap").write_text("other\n")
    assert workspace_version(tmp_path)["diff_sha256"] == version["diff_sha256"]


def test_workspace_version_without_git_is_unavailable(tmp_path):
    version = workspace_version(tmp_path)
    assert version["available"] is False and summary(version).startswith("unknown")


def test_merge_stamp_keeps_every_component_s_last_deployment():
    version = {"commit": "s" * 40, "dirty_paths": ["src/Core/x.cpp"],
               "submodules": {"src/Core": {"commit": "c" * 40}, "src/Mission": {"commit": "m" * 40}}}
    first = merge_stamp(None, {"deployed_at": "t1", "version": version, "synced_paths": ["setup", "src/Core", "src/Mission"]})
    second = merge_stamp(first, {"deployed_at": "t2", "version": version, "synced_paths": ["src/Mission"]})
    assert second["components"]["src/Core"] == {"commit": "c" * 40, "dirty": True, "dirty_paths": ["src/Core/x.cpp"],
                                                "deployed_at": "t1"}
    assert second["components"]["src/Mission"]["deployed_at"] == "t2"
    assert second["components"]["setup"]["commit"] == "s" * 40
    assert second["previous_deployed_at"] == "t1"


def _record(tmp_path: Path, **meta) -> Path:
    start = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    flight = tmp_path / "f"
    flight.mkdir()
    data = {"id": "f", "profile": "sim", "started_at": "2026-12-09T12:00:00Z", "ended_at": "2026-12-09T12:01:00Z",
            "end_reason": "cut", "software": {"source": "git", "summary": "abc"}, **meta}
    (flight / "flight.yaml").write_text(json.dumps(data))
    (flight / "timeline.jsonl").write_text("")
    (flight / "resources.jsonl").write_text("".join(
        json.dumps({"t": (start + timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%SZ"), "cpu": {"total": 10},
                    "throttled_now": "0x0", "throttled": "0x0" if s < 30 else "0x50000"}) + "\n"
        for s in range(60)))
    return flight


def test_resources_warn_on_throttling_or_under_voltage_during_the_flight(tmp_path):
    flight = _record(tmp_path)
    checks = {check.part: check for check in fr.check_resources(flight, json.loads((flight / "flight.yaml").read_text()),
                                                                 open_flight=False, now=None)}
    resources = checks["resources"]
    # 0x50000: under-voltage and throttling occurred since the first sample.
    assert resources.level == fr.WARN and "under-voltage" in resources.text and "throttled" in resources.text


def test_a_gap_in_the_resource_samples_is_a_warning(tmp_path):
    flight = _record(tmp_path)
    lines = (flight / "resources.jsonl").read_text().splitlines()
    (flight / "resources.jsonl").write_text("\n".join(lines[:10] + lines[40:]) + "\n")
    check = fr.check_resources(flight, json.loads((flight / "flight.yaml").read_text()), open_flight=False, now=None)[0]
    assert check.level == fr.WARN and "a gap of 31 s" in check.text


def test_the_logs_of_every_process_the_flight_saw(tmp_path):
    flight = _record(tmp_path)
    events = [{"event": "processes_running", "processes": [{"name": "mmwave", "pid": 1}]},
              {"event": "node_started", "node": "maneuver_controller"},
              {"event": "process_started", "node": "tf", "pid": 3}]
    (flight / "logs" / "mmwave").mkdir(parents=True)
    (flight / "logs" / "mmwave" / "output.log").write_text("x\n")
    check = fr.check_logs(flight, {"profile": "sim"}, events)[0]
    assert check.level == fr.FAIL and "maneuver_controller, tf" in check.text


def test_the_runtime_names_the_daemon_setup_and_every_process_command_line(tmp_path):
    events = [{"event": "processes_running", "processes": [{"name": "charger_gripper", "pid": 1}]},
              {"event": "process_started", "node": "tf", "pid": 3}]
    runtime = {"daemon": {"pid": 9, "started_at": "2026-12-09T11:00:00Z"},
               "setup_drift": {"state": "current"}, "environment": {"ROS_DOMAIN_ID": "0"},
               "log_levels": {"maneuver_controller": "debug", "pl_mapper": "info"}, "log_level_default": "info"}
    flight = _record(tmp_path, runtime=runtime)
    meta = json.loads((flight / "flight.yaml").read_text())
    (flight / "processes.jsonl").write_text(
        json.dumps({"name": "charger_gripper", "pid": 1, "argv": ["python3", "node.py"]}) + "\n")
    check = fr.check_runtime(flight, meta, events, open_flight=False)[0]
    assert check.level == fr.WARN and "no command line for tf (1/2 processes)" in check.text
    assert "log levels info (maneuver_controller debug)" in check.text

    with (flight / "processes.jsonl").open("a") as stream:
        stream.write(json.dumps({"name": "tf", "pid": 3, "argv": ["tf"]}) + "\n")
    check = fr.check_runtime(flight, meta, events, open_flight=False)[0]
    assert check.level == fr.OK and "2/2 processes' command lines" in check.text and "setup current" in check.text

    # The int2 fault of 2026-12-11: a stale daemon handing out debugger ports.
    stale = {**runtime, "setup_drift": {"state": "changed", "detail": "changed since ...: setup/paths.bash"},
             "debug_ports": ["CHARGER_GRIPPER_DEBUG_PORT"]}
    check = fr.check_runtime(flight, {**meta, "runtime": stale}, events, open_flight=False)[0]
    assert check.level == fr.WARN and "setup changed since it started" in check.text
    assert "CHARGER_GRIPPER_DEBUG_PORT" in check.text

    older = fr.check_runtime(flight, {**meta, "runtime": None}, events, open_flight=False)[0]
    assert older.level == fr.WARN and "an older daemon" in older.text
    assert "runtime" in {check.part for check in fr.verify_flight(flight)}


def test_compact_version_keeps_the_count_and_the_summary_of_every_dirty_path():
    from iii_drone_contracts.software_version import compact_version, summary

    version = {
        "available": True,
        "commit": "a" * 40,
        "describe": "III-v2.2-1-gaaaaaaa-dirty",
        "dirty": True,
        "dirty_paths": [f"cc_ws/file_{index:05d}" for index in range(9242)],
        "diff_sha256": "28581bef05cc9410",
    }
    compact = compact_version(version, limit=50)
    assert compact["dirty_paths"] == version["dirty_paths"][:50]
    assert compact["dirty_path_count"] == 9242
    assert compact["dirty_paths_truncated"] is True
    assert compact["diff_sha256"] == version["diff_sha256"]
    assert summary(compact) == summary(version)
    assert "9242 dirty paths" in summary(compact)
    small = compact_version({**version, "dirty_paths": ["a", "b"]})
    assert small["dirty_paths"] == ["a", "b"] and small["dirty_path_count"] == 2
    assert "dirty_paths_truncated" not in small
    assert compact_version(compact) == compact


def test_the_record_names_how_a_cut_off_flight_ended(tmp_path):
    from iii_drone_contracts import flight_record

    def state(**meta):
        (tmp_path / "flight.yaml").write_text(
            "\n".join(f"{key}: {value}" for key, value in {"id": "F", "profile": "real",
                                                          "started_at": "2026-12-14T10:00:00Z", **meta}.items()))
        _, checks = flight_record.check_record(tmp_path)
        assert checks[0].level == flight_record.OK
        return checks[0].text.split(", ", 1)[1]

    assert state(ended_at="2026-12-14T10:10:00Z", end_reason="operator_cut") == "closed (operator_cut)"
    assert state() == "open"
    assert state(cut_off="true", cut_off_kind="ended_by_power_off") == "ended by power-off"
    assert state(cut_off="true", cut_off_kind="cut_off", cut_off_repaired="true") == "cut off (repaired)"
    assert state(cut_off="true") == "cut off"
