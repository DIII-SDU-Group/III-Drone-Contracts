"""Core runtime API envelope contracts."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import API_VERSION


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)


class ApiCompatibility(ContractModel):
    api_version: str = API_VERSION
    min_client_version: str | None = None
    schema_revision: str = "v2alpha1"


class ProfileCapabilities(ContractModel):
    """Operator surfaces the active runtime profile supports.

    A reduced profile (``opti_track`` flies without payload, perception,
    overviews or a cable) rejects the other commands with
    ``ErrorCode.PROFILE_RESTRICTED``; clients hide or disable them. A runtime
    that does not advertise capabilities supports every surface.
    """

    profile: str | None = None
    payload_available: bool = True
    perception_available: bool = True
    overviews_available: bool = True
    cable_intents_available: bool = True
    simulation_available: bool = False
    # Allowed custom operation names; None allows every supported operation.
    custom_operations: list[str] | None = None
    # A mission mode whose specification allows it may start from a disarmed,
    # landed aircraft; the runtime's preflight then judges arming readiness.
    disarmed_mission_activation: bool = False


class ApiIdentity(ContractModel):
    runtime_id: str
    runtime_name: str
    profile: str | None = None
    host_label: str | None = None
    capabilities: ProfileCapabilities | None = None
    compatibility: ApiCompatibility = Field(default_factory=ApiCompatibility)
    server_time: datetime = Field(default_factory=utc_now)


class ErrorCode(str, Enum):
    AUTHENTICATION_REQUIRED = "authentication_required"
    FORBIDDEN = "forbidden"
    CONFLICT = "conflict"
    INVALID_REQUEST = "invalid_request"
    UNSUPPORTED = "unsupported"
    PROFILE_RESTRICTED = "profile_restricted"
    STALE_STATE = "stale_state"
    DEGRADED_STATE = "degraded_state"
    HANDLER_UNAVAILABLE = "handler_unavailable"
    INTERNAL_ERROR = "internal_error"


class ApiError(ContractModel):
    code: ErrorCode
    message: str
    request_id: str | None = None
    command_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=utc_now)


class CommandRejection(ApiError):
    retryable: bool = False
    degraded_reason: str | None = None
    stale_reason: str | None = None


class RequestEnvelope(ContractModel):
    request_id: str
    issued_at: datetime = Field(default_factory=utc_now)
    client_label: str | None = None
    client_version: str | None = None


class CommandRequest(RequestEnvelope):
    command_id: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class ServiceCallRequest(RequestEnvelope):
    service_type: str
    service_name: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class CommandResponse(ContractModel):
    request_id: str
    command_id: str
    accepted: bool
    message: str | None = None
    rejection: CommandRejection | None = None
    result: dict[str, Any] | None = None
    timestamp: datetime = Field(default_factory=utc_now)


class ActionStartResponse(CommandResponse):
    action_id: str | None = None
    started: bool = False


class ServiceCallResponse(ContractModel):
    request_id: str
    service_type: str
    service_name: str
    ok: bool
    result: dict[str, Any] | None = None
    error: ApiError | None = None
    timestamp: datetime = Field(default_factory=utc_now)


class Freshness(str, Enum):
    FRESH = "fresh"
    STALE = "stale"
    UNKNOWN = "unknown"


class SourceAvailability(str, Enum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    DEGRADED = "degraded"
    UNKNOWN = "unknown"


class DomainName(str, Enum):
    SYSTEM = "system"
    VEHICLE = "vehicle"
    CONTROL = "control"
    MISSION = "mission"
    OPERATION = "operation"
    PERCEPTION = "perception"
    POWERLINE = "powerline"
    MAP = "map"
    PAYLOAD = "payload"
    CONFIGURATION = "configuration"
    SIMULATION = "simulation"
    ROSBAG = "rosbag"
    EVENTS = "events"


class DomainMetadata(ContractModel):
    source_label: str | None = None
    source_timestamp: datetime | None = None
    runtime_timestamp: datetime = Field(default_factory=utc_now)
    freshness: Freshness = Freshness.UNKNOWN
    source_availability: SourceAvailability = SourceAvailability.UNKNOWN
    degraded_reason: str | None = None
    error_reason: str | None = None


class GenericDomainState(DomainMetadata):
    value: dict[str, Any] = Field(default_factory=dict)


class TelemetryFieldState(ContractModel):
    value: Any | None = None
    source: str
    source_timestamp: datetime | None = None
    freshness: Freshness = Freshness.UNKNOWN
    source_availability: SourceAvailability = SourceAvailability.UNKNOWN
    disagreement: bool = False
    detail: str | None = None


class AutoStopState(ContractModel):
    """The runtime's automatic III stop after a flight.

    On the profiles where it is enabled (``real`` and ``opti_track`` by
    default) the runtime stops III once the aircraft disarmed with no mission
    or custom operation active, or once the one active at the disarm ended
    while still disarmed: after a grace period and a re-check, through the
    operator's own ``runtime.stop`` with a reason (``auto stop: disarmed``,
    ``auto stop: mission ended while disarmed``, ``auto stop: custom operation
    ended while disarmed``).
    """

    enabled: bool = False
    # pending: the grace period runs; stopping: the stop command runs.
    state: Literal["disabled", "idle", "pending", "stopping"] = "disabled"
    detail: str | None = None
    pending_reason: str | None = None
    # ISO 8601 UTC: when the pending stop is due.
    stop_due_at: str | None = None
    last_reason: str | None = None
    last_result: Literal["stopped", "failed", "cancelled"] | None = None
    last_detail: str | None = None
    # ISO 8601 UTC.
    last_at: str | None = None


class SystemDomainState(DomainMetadata):
    latest: dict[str, Any] = Field(default_factory=dict)
    api_state: str = "unknown"
    daemon_state: str = "unknown"
    booted: bool | None = None
    active: bool | None = None
    capabilities: ProfileCapabilities | None = None
    # running: every node active; stopped: not booted or nothing meant to
    # run; transition: starting, stopping or recovering; unknown: unreadable.
    iii_state: Literal["running", "stopped", "transition", "unknown"] = "unknown"
    auto_stop: AutoStopState | None = None
    # The III log session the runtime's log sources show
    # (``flight-data/<profile>/logs/<UTC date>/<session id>/``).
    log_session_id: str | None = None
    log_session_dir: str | None = None


class OptiTrackCalibrationState(ContractModel):
    """The pose relay's body-alignment calibration (opti_track profile).

    The relay fits the fixed rotation between the OptiTrack rigid body's axes
    and the flight controller's while the aircraft is moved by hand, applies
    it when the fit is good enough, and the runtime persists it to the
    profile's parameters. Angles are degrees, Z-Y-X.
    """

    state: Literal["idle", "collecting", "succeeded", "failed", "cancelled", "unknown"] = "unknown"
    session_id: str | None = None
    message: str | None = None
    hint: str | None = None
    progress: float | None = None
    elapsed_s: float | None = None
    timeout_s: float | None = None
    rotation_deg: float | None = None
    axis_spread: float | None = None
    residual_deg: float | None = None
    uncertainty_deg: float | None = None
    lag_ms: float | None = None
    windows: int | None = None
    estimate_roll_deg: float | None = None
    estimate_pitch_deg: float | None = None
    estimate_yaw_deg: float | None = None
    result_roll_deg: float | None = None
    result_pitch_deg: float | None = None
    result_yaw_deg: float | None = None
    applied_roll_deg: float | None = None
    applied_pitch_deg: float | None = None
    applied_yaw_deg: float | None = None
    freshness: Freshness = Freshness.UNKNOWN
    timestamp: datetime | None = None
    persisted: bool | None = None
    persist_message: str | None = None


class ExternalVisionState(ContractModel):
    """Motion-capture positioning health for a PX4 that fuses external vision.

    Combines the pose relay's own health report with PX4's estimator fusion
    flags and its EKF global origin. Freshness is judged by the runtime from
    when each source was last received.
    """

    ready: bool = False
    freshness: Freshness = Freshness.UNKNOWN
    degraded_reason: str | None = None
    relay_level: Literal["ok", "warn", "error", "stale", "unknown"] = "unknown"
    relay_message: str | None = None
    relay_freshness: Freshness = Freshness.UNKNOWN
    relay_timestamp: datetime | None = None
    relay_stale: bool | None = None
    input_rate_hz: float | None = None
    output_rate_hz: float | None = None
    last_input_age_ms: float | None = None
    max_input_gap_ms: float | None = None
    lab_stamp_age_ms: float | None = None
    origin_sent: bool | None = None
    rigid_body_id: str | None = None
    ev_pos_fused: bool | None = None
    ev_hgt_fused: bool | None = None
    ev_yaw_fused: bool | None = None
    fusion_freshness: Freshness = Freshness.UNKNOWN
    fusion_timestamp: datetime | None = None
    origin_valid: bool | None = None
    origin_freshness: Freshness = Freshness.UNKNOWN
    calibration: OptiTrackCalibrationState | None = None


class VehicleDomainState(DomainMetadata):
    latest: dict[str, Any] = Field(default_factory=dict)
    telemetry_fields: dict[str, TelemetryFieldState] = Field(default_factory=dict)
    armed: bool | None = None
    in_air: bool | None = None
    nav_state: str | None = None
    flight_mode: str | None = None
    failsafe: bool | None = None
    gps_fix_type: int | None = None
    satellites_used: int | None = None
    horizontal_accuracy_m: float | None = None
    vertical_accuracy_m: float | None = None
    local_position_valid: bool | None = None
    global_position_valid: bool | None = None
    home_position_valid: bool | None = None
    estimator_healthy: bool | None = None
    arming_checks_passed: bool | None = None
    rc_link_available: bool | None = None
    battery_remaining: float | None = None
    battery_voltage_v: float | None = None
    battery_current_a: float | None = None
    battery_power_w: float | None = None
    battery_warning: int | None = None
    # Present only for profiles whose PX4 positions from external vision.
    external_vision: ExternalVisionState | None = None


class ControlDomainState(DomainMetadata):
    latest: dict[str, Any] = Field(default_factory=dict)
    owner: str = "unknown"
    active_setpoint_owner: str | None = None
    transition_target: str | None = None


class MissionModeRegistryEntry(ContractModel):
    mode_key: str
    display_name: str
    mode_id: int | None = None
    registered: bool = False
    active: bool = False
    tree_running: bool = False
    tree_finished: bool = False
    tree_success: bool | None = None
    source_timestamp: datetime | None = None
    freshness: Freshness = Freshness.UNKNOWN
    degraded_reason: str | None = None


class InspectionStartEligibility(ContractModel):
    source_timestamp: datetime | None = None
    evaluable: bool = False
    eligible: bool = False
    side: Literal["positive", "negative", "unknown"] = "unknown"
    measured_lateral_clearance_m: float | None = None
    required_lateral_clearance_m: float | None = None
    between_pylons: bool = False
    distance_from_start_boundary_m: float | None = None
    distance_to_end_boundary_m: float | None = None
    pylon_span_margin_m: float | None = None
    ingress_point_valid: bool = False
    ingress_x: float | None = None
    ingress_y: float | None = None
    ingress_z: float | None = None
    failure_reasons: list[str] = Field(default_factory=list)
    freshness: Freshness = Freshness.UNKNOWN


class MissionSpecificationIdentity(ContractModel):
    catalog_id: str | None = None
    catalog_hash: str | None = None
    entry_hash: str | None = None
    specification_asset_id: str | None = None
    behavior_tree_asset_ids: list[str] = Field(default_factory=list)
    default_catalog_id: str | None = None
    classification: Literal["production", "experimental", "test", "legacy", "unknown"] = "unknown"
    compatible_profiles: list[str] = Field(default_factory=list)
    active_profile: str = "unknown"
    temporary_override: bool = False
    experimental: bool = False
    experimental_warning: str | None = None
    catalog_ready: bool = False
    load_error: str | None = None


class MissionIntentStatus(ContractModel):
    intent_key: str
    label: str
    service_name: str
    flag_name: str
    value: bool = False
    sequence_id: int = 0
    lifecycle: Literal[
        "requested",
        "acknowledged_onboard",
        "effect_active",
        "cleared",
        "completed",
        "rejected",
        "timed_out",
    ] = "cleared"
    detail: str | None = None
    updated_at: datetime | None = None


class BatteryPolicyState(ContractModel):
    level: Literal["normal", "low", "critical", "unknown"] = "unknown"
    recharge_imminent: bool | None = None
    recharge_threshold_value: float | None = None
    recharge_threshold_unit: str = "V"
    recharge_threshold_source: str = "configuration_server"
    debounce_seconds: float | None = None
    endurance_seconds: float | None = None
    endurance_detail: str = "unavailable without a calibrated usable-capacity model"
    automatic_policy_onboard: bool = True


class OperationalSafetyState(ContractModel):
    status: Literal[
        "normal",
        "safe_recovery",
        "failsafe",
        "mission_error",
        "perception_loss",
        "charging_failure",
        "transition_timeout",
    ] = "normal"
    summary: str = "Normal operation"
    operator_action: str = "Continue monitoring"
    stop_required: bool = False
    source: str = "runtime fusion"
    recent_context: list[dict[str, Any]] = Field(default_factory=list)


class InspectionPreflightItem(ContractModel):
    key: str
    label: str
    passed: bool = False
    hard_gate: bool = True
    source: str = "unknown"
    detail: str | None = None
    acknowledgement_required: bool = False


class InspectionPreflight(ContractModel):
    ready: bool = False
    items: list[InspectionPreflightItem] = Field(default_factory=list)
    advisory_acknowledgement_policy: Literal["informational", "explicit"] = "informational"
    generated_at: datetime = Field(default_factory=utc_now)


class MissionDomainState(DomainMetadata):
    latest: dict[str, Any] = Field(default_factory=dict)
    active_spec_id: str | None = None
    mission_state: str = "unknown"
    required_modes_registered: bool | None = None
    modes: list[MissionModeRegistryEntry] = Field(default_factory=list)
    inspection_start_eligibility: InspectionStartEligibility | None = None
    specification: MissionSpecificationIdentity = Field(default_factory=MissionSpecificationIdentity)
    intents: list[MissionIntentStatus] = Field(default_factory=list)
    battery_policy: BatteryPolicyState = Field(default_factory=BatteryPolicyState)
    operational_safety: OperationalSafetyState = Field(default_factory=OperationalSafetyState)
    preflight: InspectionPreflight = Field(default_factory=InspectionPreflight)


class OperationDomainState(DomainMetadata):
    latest: dict[str, Any] = Field(default_factory=dict)
    active_operation_id: str | None = None
    active_operation_type: str | None = None
    status: str = "idle"


class PerceptionDomainState(DomainMetadata):
    latest: dict[str, Any] = Field(default_factory=dict)
    pl_mapper_state: str = "unknown"
    pl_direction_status: str = "unknown"
    hough_status: str = "unknown"


class PylonEndpoint(ContractModel):
    id: int
    x: float
    y: float


class PylonOverviewStatus(ContractModel):
    valid: bool = False
    pylon_count: int = 0
    pylon_ids: list[int] = Field(default_factory=list)
    frame_id: str = ""
    pylons: list[PylonEndpoint] = Field(default_factory=list)
    overview_in_frame: bool = False
    overview_gnss_only: bool = False
    overview_source: str = "none"
    persistence_file_present: bool = False
    source_timestamp: datetime | None = None
    freshness: Freshness = Freshness.UNKNOWN
    degraded_reason: str | None = None


class Point3(ContractModel):
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


class ProjectionPlane(ContractModel):
    point: Point3 = Field(default_factory=Point3)
    normal: Point3 = Field(default_factory=Point3)


class PowerlineLineGeometry(ContractModel):
    id: int
    position: Point3 = Field(default_factory=Point3)
    projected_position: Point3 = Field(default_factory=Point3)
    in_field_of_view: bool = False


class PowerlineGeometry(ContractModel):
    lines: list[PowerlineLineGeometry] = Field(default_factory=list)
    projection_plane: ProjectionPlane = Field(default_factory=ProjectionPlane)
    source_timestamp: datetime | None = None


class PowerlineDomainState(DomainMetadata):
    latest: dict[str, Any] = Field(default_factory=dict)
    stored_overview_status: str = "unknown"
    live_perception_status: str = "unknown"
    pylon_overview: PylonOverviewStatus = Field(default_factory=PylonOverviewStatus)
    live_geometry: PowerlineGeometry = Field(default_factory=PowerlineGeometry)
    stored_geometry: PowerlineGeometry = Field(default_factory=PowerlineGeometry)
    stored_overview_source: str = "none"
    stored_overview_valid: bool = False
    stored_overview_gnss_only: bool = False


class PayloadDomainState(DomainMetadata):
    latest: dict[str, Any] = Field(default_factory=dict)
    gripper_status: str = "unknown"
    charger_status: str = "unknown"
    battery_voltage: float | None = None
    charging_power: float | None = None


class ConfigurationDomainState(DomainMetadata):
    latest: dict[str, Any] = Field(default_factory=dict)
    active_snapshot_id: str | None = None
    pending_edits: bool = False
    unsaved: bool = False
    non_default: bool = False


class SimulationDomainState(DomainMetadata):
    latest: dict[str, Any] = Field(default_factory=dict)
    profile: str = "unknown"
    px4_gazebo_status: str = "unknown"


class RosbagRecording(ContractModel):
    """One flight-recorder recording, a segment of a flight.

    Stored as ``<storage_root>/<date>/<segment>/<YYYY-MM-DD_HH-MM-SSZ>/``;
    ``recording_id`` is that path relative to the storage root. The end
    fields come from the recording's ``segment.yaml`` once it is finished.
    """

    recording_id: str
    date: str
    segment: str
    path: str | None = None
    # finished: rosbag2 closed the bag; recording: the recorder is writing it;
    # incomplete: neither (the recorder stopped without closing it).
    state: Literal["finished", "recording", "incomplete"] = "incomplete"
    started_at: str | None = None
    start_reason: str | None = None
    ended_at: str | None = None
    end_reason: str | None = None
    flight_id: str | None = None
    mission_id: str | None = None
    profile: str | None = None
    topic_count: int | None = None
    size_bytes: int | None = None


class Px4LogStaging(ContractModel):
    """The runtime host's PX4 log stager.

    Only while the aircraft is disarmed and III is stopped (on entering that
    state, and once on connecting to PX4 in it) the runtime downloads every
    closed PX4 log not staged yet, newest first, to
    ``/home/iii/ws/flight-data/<profile>/px4-logs/<UTC date>/<UTC start>Z.ulg``.
    Arming or III starting cancels a download. The profile is this runtime's
    for a log recorded in its session, else the one its flight recordings
    show, else ``unknown``.
    """

    enabled: bool = False
    # disabled: the runtime profile has no flight-data folder;
    # waiting_for_disarm: armed (or the arm state is unknown);
    # waiting_for_iii_stop: disarmed, but III runs (or its state is unknown);
    # waiting_for_log_close: disarmed with III stopped, waiting before the
    # next download; draining: PX4 is still sending a cancelled download
    # (MAVSDK cannot stop one), so the next one waits.
    state: Literal[
        "disabled",
        "idle",
        "waiting_for_disarm",
        "waiting_for_iii_stop",
        "waiting_for_log_close",
        "downloading",
        "draining",
    ] = "idle"
    detail: str | None = None
    # This runtime profile's px4-logs directory.
    directory: str | None = None
    # The log being downloaded, relative to its profile's px4-logs directory;
    # progress is 0..1.
    current_file: str | None = None
    current_profile: str | None = None
    current_size_bytes: int | None = None
    progress: float | None = None
    # Closed PX4 logs not staged yet, as of the last listing.
    pending_count: int | None = None
    # Logs staged since the runtime started.
    staged_count: int = 0
    last_staged_file: str | None = None
    last_staged_size_bytes: int | None = None
    # ISO 8601 UTC.
    last_staged_at: str | None = None
    last_error: str | None = None
    last_error_at: str | None = None


class RosbagDomainState(DomainMetadata):
    """The runtime host's flight data: the flight recorder and PX4 logs.

    The flight recorder records every flight by itself. A flight is split into
    segments (``manual``, ``custom-operation`` or the mission catalog id), each
    its own recording, under ``storage_root``
    (``/home/iii/ws/flight-data/<profile>/rosbags``).
    """

    latest: dict[str, Any] = Field(default_factory=dict)
    recording: bool = False
    # "manual", "custom-operation" or a mission catalog id; None when idle.
    segment: str | None = None
    recording_id: str | None = None
    output_dir: str | None = None
    storage_root: str | None = None
    # ISO 8601 UTC.
    started_at: str | None = None
    duration_seconds: float | None = None
    # recorder_started, takeoff, mission_started, mission_ended,
    # custom_operation_started, custom_operation_ended or recorder_restarted.
    start_reason: str | None = None
    flight_id: str | None = None
    airborne: bool | None = None
    mission_active: bool | None = None
    mission_id: str | None = None
    custom_operation_active: bool | None = None
    topic_count: int | None = None
    size_bytes: int | None = None
    free_space_bytes: int | None = None
    recording_error: str | None = None
    # Newest first.
    recordings: list[RosbagRecording] = Field(default_factory=list)
    # None when the runtime does not stage PX4 logs (no PX4 link configured).
    px4_logs: Px4LogStaging | None = None


class EventsDomainState(DomainMetadata):
    latest: dict[str, Any] = Field(default_factory=dict)
    recent_events: list["OperatorEvent"] = Field(default_factory=list)


DomainState = (
    SystemDomainState
    | VehicleDomainState
    | ControlDomainState
    | MissionDomainState
    | OperationDomainState
    | PerceptionDomainState
    | PowerlineDomainState
    | PayloadDomainState
    | ConfigurationDomainState
    | SimulationDomainState
    | RosbagDomainState
    | EventsDomainState
    | GenericDomainState
)


class OperatorStateSnapshot(ContractModel):
    compatibility: ApiCompatibility = Field(default_factory=ApiCompatibility)
    generated_at: datetime = Field(default_factory=utc_now)
    system: SystemDomainState = Field(default_factory=SystemDomainState)
    vehicle: VehicleDomainState = Field(default_factory=VehicleDomainState)
    control: ControlDomainState = Field(default_factory=ControlDomainState)
    mission: MissionDomainState = Field(default_factory=MissionDomainState)
    operation: OperationDomainState = Field(default_factory=OperationDomainState)
    perception: PerceptionDomainState = Field(default_factory=PerceptionDomainState)
    powerline: PowerlineDomainState = Field(default_factory=PowerlineDomainState)
    map: GenericDomainState = Field(default_factory=lambda: GenericDomainState(source_label="runtime_map"))
    payload: PayloadDomainState = Field(default_factory=PayloadDomainState)
    configuration: ConfigurationDomainState = Field(default_factory=ConfigurationDomainState)
    simulation: SimulationDomainState = Field(default_factory=SimulationDomainState)
    rosbag: RosbagDomainState = Field(default_factory=RosbagDomainState)
    events: EventsDomainState = Field(default_factory=EventsDomainState)
    command_results: list["CommandResultMessage"] = Field(default_factory=list)


class OperatorStatePatch(ContractModel):
    domain: DomainName
    state: DomainState
    patch_id: str | None = None
    generated_at: datetime = Field(default_factory=utc_now)


class EventSource(str, Enum):
    RUNTIME = "runtime"
    GC_PROXY = "gc_proxy"
    FRONTEND = "frontend"
    CLI = "cli"
    ROS = "ros"


class OperatorEvent(ContractModel):
    event_id: str
    source: EventSource
    category: str
    severity: Literal["debug", "info", "warning", "error", "critical"] = "info"
    message: str
    request_id: str | None = None
    command_id: str | None = None
    domain: DomainName | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=utc_now)


class CommandResultMessage(ContractModel):
    request_id: str
    command_id: str
    status: Literal["accepted", "running", "succeeded", "failed", "rejected", "cancelled"]
    action_id: str | None = None
    result: dict[str, Any] | None = None
    rejection: CommandRejection | None = None
    timestamp: datetime = Field(default_factory=utc_now)


class WebSocketMessage(ContractModel):
    message_type: Literal["snapshot", "patch", "event", "command_result"]
    message_id: str
    payload: OperatorStateSnapshot | OperatorStatePatch | OperatorEvent | CommandResultMessage
    sent_at: datetime = Field(default_factory=utc_now)
