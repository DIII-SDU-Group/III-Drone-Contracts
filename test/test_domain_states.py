import pytest
from pydantic import ValidationError

from iii_drone_contracts import (
    ConfigurationDomainState,
    ControlDomainState,
    DomainName,
    EventSource,
    ExternalVisionState,
    FlightDataDomainState,
    FlightDataPx4Reboot,
    FlightDataStatus,
    FlightSegment,
    FlightSummary,
    FlightTimeline,
    FlightTimelineEvent,
    MissionDomainState,
    MissionModeRegistryEntry,
    MissionSpecificationIdentity,
    OperatorEvent,
    OperatorStatePatch,
    OperatorStateSnapshot,
    PayloadDomainState,
    ProfileCapabilities,
    SystemDomainState,
    VehicleDomainState,
)


def test_operator_snapshot_contains_all_agreed_domains():
    snapshot = OperatorStateSnapshot()

    for domain in [
        "system",
        "vehicle",
        "control",
        "mission",
        "operation",
        "perception",
        "powerline",
        "payload",
        "configuration",
        "simulation",
        "flight_data",
        "events",
    ]:
        assert hasattr(snapshot, domain)
        state = getattr(snapshot, domain)
        assert hasattr(state, "source_timestamp")
        assert hasattr(state, "runtime_timestamp")
        assert hasattr(state, "freshness")
        assert hasattr(state, "source_availability")
        assert hasattr(state, "degraded_reason")
        assert hasattr(state, "error_reason")


def test_per_domain_patches_validate():
    patches = [
        OperatorStatePatch(domain=DomainName.VEHICLE, state=VehicleDomainState(armed=True, in_air=False)),
        OperatorStatePatch(domain=DomainName.CONTROL, state=ControlDomainState(owner="px4_hold")),
        OperatorStatePatch(domain=DomainName.PAYLOAD, state=PayloadDomainState(gripper_status="open")),
        OperatorStatePatch(
            domain=DomainName.CONFIGURATION,
            state=ConfigurationDomainState(pending_edits=True, unsaved=True),
        ),
    ]

    for patch in patches:
        assert OperatorStatePatch.model_validate_json(patch.model_dump_json()).domain == patch.domain


def test_events_domain_supports_runtime_and_local_sources():
    runtime_event = OperatorEvent(
        event_id="runtime-1",
        source=EventSource.RUNTIME,
        category="health",
        message="daemon degraded",
    )
    local_event = OperatorEvent(
        event_id="frontend-1",
        source=EventSource.FRONTEND,
        category="session",
        message="reconnecting",
    )
    snapshot = OperatorStateSnapshot()
    snapshot.events.recent_events = [runtime_event, local_event]

    actual = OperatorStateSnapshot.model_validate_json(snapshot.model_dump_json())

    assert [event.source for event in actual.events.recent_events] == [
        EventSource.RUNTIME,
        EventSource.FRONTEND,
    ]


def test_mission_domain_has_typed_mode_registry_entries():
    state = MissionDomainState(
        active_spec_id="inspection.yaml",
        required_modes_registered=True,
        modes=[
            MissionModeRegistryEntry(
                mode_key="inspection_demo",
                display_name="Inspection Demo",
                mode_id=30,
                registered=True,
                active=True,
                tree_running=True,
                freshness="fresh",
            )
        ],
    )

    payload = state.model_dump(mode="json")
    assert payload["modes"][0]["mode_key"] == "inspection_demo"
    assert payload["modes"][0]["mode_id"] == 30
    assert payload["modes"][0]["tree_success"] is None


def test_mission_selection_is_reported_as_drone_state():
    unknown = MissionSpecificationIdentity()
    assert unknown.selection_source == "unknown"
    assert unknown.selection_persisted is None

    state = MissionDomainState(
        specification=MissionSpecificationIdentity(
            catalog_id="inspection-production",
            default_catalog_id="inspection-production",
            selection_source="fallback",
            selection_note="the stored mission selection field-hover changed since it was selected",
            selection_persisted=True,
            last_selection_refusal="mission selection refused: PX4 reports the vehicle armed",
            last_selection_refusal_at="2026-12-09T12:00:00Z",
        )
    )
    payload = MissionDomainState.model_validate_json(state.model_dump_json()).specification
    assert payload.selection_source == "fallback"
    assert payload.selection_note.startswith("the stored mission selection")
    assert payload.last_selection_refusal.endswith("armed")
    assert payload.last_selection_refusal_at.year == 2026
    with pytest.raises(ValidationError):
        MissionSpecificationIdentity(selection_source="browser")


def test_vehicle_external_vision_block_is_optional_and_round_trips():
    assert VehicleDomainState().external_vision is None
    state = VehicleDomainState(
        external_vision=ExternalVisionState(
            ready=True,
            freshness="fresh",
            relay_level="ok",
            relay_freshness="fresh",
            relay_stale=False,
            input_rate_hz=120.0,
            last_input_age_ms=8.0,
            origin_sent=True,
            rigid_body_id="1",
            ev_pos_fused=True,
            ev_hgt_fused=True,
            ev_yaw_fused=True,
            fusion_freshness="fresh",
            origin_valid=True,
            origin_freshness="fresh",
        )
    )

    actual = VehicleDomainState.model_validate_json(state.model_dump_json()).external_vision

    assert actual.ready is True
    assert actual.relay_level == "ok"
    assert (actual.ev_pos_fused, actual.ev_hgt_fused, actual.ev_yaw_fused) == (True, True, True)
    assert ExternalVisionState().relay_level == "unknown"
    assert ExternalVisionState().freshness == "unknown"


def test_system_domain_carries_profile_capabilities_to_operator_clients():
    snapshot = OperatorStateSnapshot()
    assert snapshot.system.capabilities is None
    snapshot.system = SystemDomainState(
        capabilities=ProfileCapabilities(profile="opti_track", payload_available=False, custom_operations=["hover"])
    )

    actual = OperatorStateSnapshot.model_validate_json(snapshot.model_dump_json()).system.capabilities

    assert actual.profile == "opti_track"
    assert actual.payload_available is False
    assert actual.custom_operations == ["hover"]


DAEMON_FLIGHT_DATA = {
    "root": "/home/iii/ws/flight-data",
    "profile": "opti_track",
    "flight": {
        "id": "2026-12-02_14-02-10Z",
        "dir": "/home/iii/ws/flight-data/opti_track/2026-12-02/2026-12-02_14-02-10Z",
        "started_at": "2026-12-02T14:02:10Z",
        "start_reason": "cut",
        "armed": False,
        "in_air": False,
        "takeoffs": 1,
        "airborne_seconds": 412.0,
        "missions": ["opti-track-hover"],
        "mission_active": True,
        "mission_id": "opti-track-hover",
        "custom_operation_active": False,
        "gripper_closed": None,
        "cut_hold": "mission",
        "flown": True,
    },
    "recording": {
        "active": True,
        "pid": 4242,
        "bag_dir": "/home/iii/ws/flight-data/opti_track/2026-12-02/2026-12-02_14-02-10Z/rosbag",
        "size_bytes": 1024,
        "topic_count": 31,
        "started_at": "2026-12-02T14:02:11Z",
        "error": None,
    },
    "px4_link": {"connected": True, "armed": False, "in_air": False, "landed_state": "on_ground", "error": None},
    "px4_log": {
        "state": "downloading",
        "blocking": True,
        "file": "2026-12-02_14-03-01Z.ulg",
        "flight_id": "2026-12-02_14-02-10Z",
        "size_bytes": 16009415,
        "progress": 0.4,
        "eta_seconds": 42.0,
        "pending_count": 2,
        "pending_bytes": 32_000_000,
        "missing_count": 0,
        "unattributed_count": 3,
        "request": {
            "id": "1764684000-1", "flights": ["2026-12-02_14-02-10Z"], "state": "running",
            "detail": "downloading", "done": 0, "total": 1, "error": None,
            "files": [{"flight_id": "2026-12-02_14-02-10Z", "file": "2026-12-02_14-12-41Z.ulg",
                       "size": 16009415, "state": "downloading"}],
            "started_at": "2026-12-02T14:20:00Z", "finished_at": None,
        },
        "sd_card": {"dirs_max": 0, "free_bytes": 30_000_000_000, "total_bytes": 31_000_000_000,
                    "log_count": 12, "listed_bytes": 900_000_000, "error": None},
        "at_risk": [],
        "warning": None,
        "last_listed_at": "2026-12-02T14:12:45Z",
        "last_pulled": None,
        "arming_lock": {"engaged": True, "acknowledged": True, "ack_age_seconds": 1.2, "detail": "refusing"},
        "last_error": None,
        "detail": "downloading PX4 log 2026-12-02_14-12-41Z.ulg into 2026-12-02_14-02-10Z",
    },
    "storage": {"used_bytes": 10, "budget_bytes": 40_000_000_000, "min_free_bytes": 15_000_000_000, "free_bytes": 50_000_000_000},
    "a_field_a_newer_daemon_adds": 1,
}


def test_flight_data_status_reads_the_daemons_object_and_ignores_new_fields():
    status = FlightDataStatus.model_validate(DAEMON_FLIGHT_DATA)

    assert status.flight.cut_hold == "mission"
    assert status.px4_log.blocking is True and status.px4_log.eta_seconds == 42.0
    assert status.px4_log.request.files[0]["state"] == "downloading"
    assert status.px4_log.sd_card.free_bytes == 30_000_000_000
    assert "auto_stop" not in FlightDataStatus.model_fields
    assert status.storage.free_bytes == 50_000_000_000
    # No open flight, no daemon parts: defaults.
    empty = FlightDataStatus.model_validate({"root": "/r", "profile": "sim", "flight": None})
    assert empty.flight is None and empty.px4_log.blocking is False and empty.recording.active is False
    with pytest.raises(ValidationError):
        FlightDataStatus.model_validate({"flight": {"id": "x", "cut_hold": "armed"}})


def test_flight_data_domain_carries_the_daemon_status_and_the_flights():
    status = FlightDataStatus.model_validate(DAEMON_FLIGHT_DATA)
    state = FlightDataDomainState(
        root=status.root,
        profile=status.profile,
        flight=status.flight,
        recording=status.recording,
        px4_link=status.px4_link,
        px4_log=status.px4_log,
        storage=status.storage,
        flights=[
            FlightSummary(id="2026-12-02_14-02-10Z", open=True, flown=True, takeoffs=1),
            FlightSummary(
                id="2026-12-02_13-40-02Z",
                ended_at="2026-12-02T14:02:10Z",
                end_reason="cut",
                flown=False,
                px4_logs=[{"file": "2026-12-02_13-41-00Z.ulg", "size": 10, "state": "on_px4",
                           "listed": "2026-12-02T13:41:00Z"}],
            ),
        ],
    )

    actual = OperatorStatePatch.model_validate_json(
        OperatorStatePatch(domain=DomainName.FLIGHT_DATA, state=state).model_dump_json()
    ).state

    assert isinstance(actual, FlightDataDomainState)
    assert actual.px4_log.blocking is True
    assert actual.flights[0].open is True
    assert actual.flights[1].flown is False and actual.flights[1].px4_logs[0].state == "on_px4"
    assert FlightDataDomainState().px4_log is None
    assert "rosbag" not in OperatorStateSnapshot.model_fields
    assert DomainName.FLIGHT_DATA.value == "flight_data"


def test_flight_data_status_reads_the_daemons_px4_reboot():
    # As Supervision's Px4Rebooter reports a reboot whose link dropped.
    raw = {
        **DAEMON_FLIGHT_DATA,
        "px4_link": {"connected": False, "armed": None, "in_air": None, "landed_state": None,
                     "error": "PX4 heartbeat lost"},
        "px4_reboot": {
            "active": True, "state": "returning", "id": 2, "requested_at": "2026-12-03T19:20:00Z",
            "forced": False, "overridden": [], "seconds": None, "link_dropped_after_seconds": 1.4,
            "heartbeat_after_seconds": None, "parameters_after_seconds": None, "clock": None,
            "error": None, "detail": "waiting for PX4's heartbeat", "elapsed_seconds": 12.3,
            "a_field_a_newer_daemon_adds": True,
        },
    }

    status = FlightDataStatus.model_validate(raw)

    reboot = status.px4_reboot
    assert reboot.active is True and reboot.state == "returning" and reboot.id == 2
    assert reboot.link_dropped_after_seconds == 1.4 and reboot.elapsed_seconds == 12.3
    assert reboot.overdue is False and reboot.planned_link_loss is True
    reboot.overdue = True
    assert reboot.planned_link_loss is False
    # A daemon without the reboot (older): idle, never a planned link loss.
    older = FlightDataStatus.model_validate({"root": "/r", "profile": "sim"})
    assert older.px4_reboot.state == "idle" and older.px4_reboot.planned_link_loss is False
    assert FlightDataDomainState().px4_reboot is None

    state = FlightDataDomainState(px4_reboot=FlightDataPx4Reboot(state="done", seconds=41.0, timeout_seconds=180.0))
    actual = OperatorStatePatch.model_validate_json(
        OperatorStatePatch(domain=DomainName.FLIGHT_DATA, state=state).model_dump_json()
    ).state
    assert actual.px4_reboot.state == "done" and actual.px4_reboot.seconds == 41.0
    assert actual.px4_reboot.timeout_seconds == 180.0


def test_flight_timeline_carries_events_and_segments():
    timeline = FlightTimeline(
        flight=FlightSummary(id="2026-12-02_14-02-10Z"),
        events=[FlightTimelineEvent(t="2026-12-02T14:03:01Z", event="armed")],
        segments=[
            FlightSegment(kind="ground", label="Ground before first arm", start="2026-12-02T14:02:10Z", end="2026-12-02T14:03:01Z", duration_seconds=51.0),
            FlightSegment(kind="mission", label="Mission opti-track-hover", start="2026-12-02T14:03:05Z", details={"mission_id": "opti-track-hover"}),
        ],
    )

    actual = FlightTimeline.model_validate_json(timeline.model_dump_json())

    assert actual.segments[1].end is None
    with pytest.raises(ValidationError):
        FlightSegment(kind="hover", label="x")


def test_system_domain_carries_iii_state_and_the_flights_log_folder():
    state = SystemDomainState(
        booted=True,
        active=False,
        iii_state="stopped",
        log_session_id="2026-12-01_14-15-02Z",
        log_session_dir="/home/iii/ws/flight-data/real/2026-12-01/2026-12-01_14-15-02Z/logs",
    )

    actual = OperatorStatePatch.model_validate_json(
        OperatorStatePatch(domain=DomainName.SYSTEM, state=state).model_dump_json()
    ).state

    assert actual.iii_state == "stopped"
    assert actual.log_session_id == "2026-12-01_14-15-02Z"
    assert SystemDomainState().iii_state == "unknown"
    assert "auto_stop" not in SystemDomainState.model_fields
    with pytest.raises(ValidationError):
        SystemDomainState(iii_state="booting")


def test_powerline_domain_carries_overview_capture_records_and_origin():
    from datetime import datetime, timezone

    from iii_drone_contracts import (
        OVERVIEW_CAPTURE_MAX_AGE_SECONDS,
        OverviewCapture,
        OverviewOrigin,
        PowerlineDomainState,
        PylonOverviewStatus,
    )

    origin = OverviewOrigin(valid=True, ref_timestamp_us=5_000_000, ref_lat_deg=55.3675, ref_lon_deg=10.4312, ref_alt_m=12.0)
    capture = OverviewCapture(
        format_version=3,
        profile="real",
        captured_at=datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc),
        flight_id="2026-12-04T09-58-01Z",
        source="live_mapper_store",
        capture_origin=origin,
        gnss_fix_type=6,
        gnss_fix="RTK fixed",
        gnss_eph_m=0.014,
        gnss_epv_m=0.021,
        item_count=4,
    )
    state = PowerlineDomainState(
        stored_overview_valid=True,
        stored_overview_profile="real",
        stored_overview_world_origin=origin,
        stored_overview_capture=capture,
        pylon_overview=PylonOverviewStatus(valid=True, profile="real", world_origin=origin, captures=[capture, capture]),
    )
    restored = PowerlineDomainState.model_validate(state.model_dump(mode="json"))
    assert restored.stored_overview_capture == capture
    assert restored.pylon_overview.captures[1].gnss_fix == "RTK fixed"
    assert restored.stored_overview_world_origin.ref_timestamp_us == 5_000_000
    assert restored.overview_capture_max_age_s == OVERVIEW_CAPTURE_MAX_AGE_SECONDS == 43200.0
    # Older runtimes send none of the new fields.
    legacy = PowerlineDomainState.model_validate({"stored_overview_valid": True})
    assert legacy.stored_overview_capture is None
    assert legacy.pylon_overview.captures == []
