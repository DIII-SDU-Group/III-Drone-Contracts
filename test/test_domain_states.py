import pytest
from pydantic import ValidationError

from iii_drone_contracts import (
    AutoStopState,
    ConfigurationDomainState,
    ControlDomainState,
    DomainName,
    EventSource,
    ExternalVisionState,
    MissionDomainState,
    MissionModeRegistryEntry,
    OperatorEvent,
    OperatorStatePatch,
    OperatorStateSnapshot,
    PayloadDomainState,
    ProfileCapabilities,
    Px4LogStaging,
    RosbagDomainState,
    RosbagRecording,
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
        "rosbag",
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


def test_rosbag_domain_reports_the_flight_recorder_and_its_recordings():
    state = RosbagDomainState(
        recording=True,
        segment="manual",
        recording_id="2026-12-01/manual/2026-12-01_14-15-02Z",
        started_at="2026-12-01T14:15:02Z",
        start_reason="takeoff",
        flight_id="2026-12-01_14-15-02Z",
        airborne=True,
        mission_active=False,
        custom_operation_active=False,
        topic_count=42,
        recordings=[
            RosbagRecording(
                recording_id="2026-12-01/manual/2026-12-01_14-15-02Z",
                date="2026-12-01",
                segment="manual",
                state="recording",
            )
        ],
    )

    actual = OperatorStatePatch.model_validate_json(
        OperatorStatePatch(domain=DomainName.ROSBAG, state=state).model_dump_json()
    ).state

    assert actual.segment == "manual"
    assert actual.recordings[0].state == "recording"
    # Recordings are never started or stopped from outside: no owner.
    assert "owner" not in RosbagDomainState.model_fields
    assert "available_topics" not in RosbagDomainState.model_fields
    with pytest.raises(ValidationError):
        RosbagRecording(recording_id="x", date="2026-12-01", segment="manual", state="stopped")


def test_rosbag_domain_carries_the_px4_log_stager_state():
    state = RosbagDomainState(
        storage_root="/home/iii/ws/flight-data/real/rosbags",
        px4_logs=Px4LogStaging(
            enabled=True,
            state="downloading",
            detail="downloading 2026-12-01/2026-12-01_14-15-02Z.ulg",
            directory="/home/iii/ws/flight-data/real/px4-logs",
            current_file="2026-12-01/2026-12-01_14-15-02Z.ulg",
            current_size_bytes=29_700_000,
            progress=0.4,
            current_profile="real",
            pending_count=3,
            staged_count=1,
            last_staged_file="/home/iii/ws/flight-data/real/px4-logs/2026-12-01/2026-12-01_10-00-00Z.ulg",
            last_staged_size_bytes=12_000_000,
            last_staged_at="2026-12-01T10:06:00Z",
        ),
    )

    actual = OperatorStatePatch.model_validate_json(
        OperatorStatePatch(domain=DomainName.ROSBAG, state=state).model_dump_json()
    ).state

    assert actual.px4_logs.state == "downloading"
    assert actual.px4_logs.progress == 0.4
    assert actual.px4_logs.pending_count == 3 and actual.px4_logs.staged_count == 1
    assert Px4LogStaging(state="draining").state == "draining"
    # Closed gate: armed, or disarmed with III running.
    assert Px4LogStaging(state="waiting_for_disarm").state == "waiting_for_disarm"
    assert Px4LogStaging(state="waiting_for_iii_stop").state == "waiting_for_iii_stop"
    with pytest.raises(ValidationError):
        Px4LogStaging(state="waiting")


def test_system_domain_carries_iii_state_auto_stop_and_log_session():
    state = SystemDomainState(
        booted=True,
        active=False,
        iii_state="stopped",
        auto_stop=AutoStopState(
            enabled=True,
            state="idle",
            detail="III stopped automatically after disarm (auto stop: disarmed)",
            last_reason="auto stop: disarmed",
            last_result="stopped",
            last_at="2026-12-01T14:20:05Z",
        ),
        log_session_id="2026-12-01_14-15-02Z",
        log_session_dir="/home/iii/ws/flight-data/real/logs/2026-12-01/2026-12-01_14-15-02Z",
    )

    actual = OperatorStatePatch.model_validate_json(
        OperatorStatePatch(domain=DomainName.SYSTEM, state=state).model_dump_json()
    ).state

    assert actual.iii_state == "stopped"
    assert actual.auto_stop.last_result == "stopped"
    assert actual.auto_stop.last_reason == "auto stop: disarmed"
    assert actual.log_session_id == "2026-12-01_14-15-02Z"
    assert SystemDomainState().iii_state == "unknown" and SystemDomainState().auto_stop is None
    with pytest.raises(ValidationError):
        AutoStopState(state="armed")
    with pytest.raises(ValidationError):
        SystemDomainState(iii_state="booting")
    assert RosbagDomainState().px4_logs is None
    with pytest.raises(ValidationError):
        Px4LogStaging(state="uploading")
