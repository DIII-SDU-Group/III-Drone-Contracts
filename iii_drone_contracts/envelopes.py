"""Core runtime API envelope contracts."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import API_VERSION
from .lifecycle import LifecycleOperation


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
    FLIGHT_DATA = "flight_data"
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
    # The flight whose logs the runtime's log sources show: the system
    # daemon's open flight (``flight-data/<profile>/<UTC date>/<flight id>/``),
    # its ``logs/`` folder.
    log_session_id: str | None = None
    log_session_dir: str | None = None
    # The system daemon's running lifecycle operation, else its last one
    # (boot, start, stop, restart, shutdown, a service command), step by step.
    lifecycle_operation: LifecycleOperation | None = None


class OptiTrackCalibrationState(ContractModel):
    """The pose relay's body-alignment calibration (opti_track profile).

    The relay fits the fixed rotation between the OptiTrack rigid body's axes
    and the flight controller's while the aircraft is moved by hand; when the
    fit is good enough the runtime saves it to the aircraft's calibration
    file and the relay reloads it. The relay forwards poses to PX4 only with
    a valid calibration of its rigid body from that file (``calibrated``).
    Angles are degrees, Z-Y-X; ``applied_*`` is the file's calibration the
    relay uses, unset while it has none.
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
    rigid_body_id: int | None = None
    # The calibration file the relay reads, whether it holds a valid
    # calibration of the rigid body (the relay forwards only then), and why
    # not; when and how that calibration was made.
    calibration_file: str | None = None
    calibrated: bool | None = None
    calibration_message: str | None = None
    calibrated_at: str | None = None
    calibration_source: str | None = None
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
    # The relay forwards poses to PX4 only with a valid calibration
    # (relay_calibrated); relay_forwarding: it forwards fresh poses now.
    relay_calibrated: bool | None = None
    relay_forwarding: bool | None = None
    relay_calibration_message: str | None = None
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
    # The selection is drone state, persisted on the vehicle by the mission
    # executor (docs/mission-and-behavior-layer.md, "Mission selection"):
    # "default" (nothing stored), "selected" (by an operator since the
    # executor started), "restored" (from the vehicle's store at start) or
    # "fallback" (the stored selection could not be restored; selection_note
    # says why). "unknown" before the executor reports it.
    selection_source: Literal["default", "selected", "restored", "fallback", "unknown"] = "unknown"
    selection_note: str | None = None
    # The vehicle's store holds the active selection (it survives a restart).
    selection_persisted: bool | None = None
    # The last selection the executor refused, and when.
    last_selection_refusal: str | None = None
    last_selection_refusal_at: datetime | None = None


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


# A stored overview older than this needs the operator's confirmation before a
# mission that uses it starts: with RTK it is only valid for the base session
# it was captured in, and a new session (a new base survey-in) shifts it.
OVERVIEW_CAPTURE_MAX_AGE_SECONDS = 12 * 3600.0


class OverviewOrigin(ContractModel):
    """The PX4 EKF origin a set of world coordinates is in (vehicle_local_position ref_*)."""

    valid: bool = False
    ref_timestamp_us: int = 0
    ref_lat_deg: float | None = None
    ref_lon_deg: float | None = None
    ref_alt_m: float | None = None


class OverviewCapture(ContractModel):
    """How and when a stored overview (or one pylon endpoint) was captured."""

    format_version: int = 0
    profile: str = ""
    captured_at: datetime | None = None
    flight_id: str = ""
    source: str = ""
    capture_origin: OverviewOrigin = Field(default_factory=OverviewOrigin)
    gnss_fix_type: int = 0
    gnss_fix: str = "unknown"
    gnss_eph_m: float | None = None
    gnss_epv_m: float | None = None
    position_eph_m: float | None = None
    position_epv_m: float | None = None
    dead_reckoning: bool = False
    item_count: int = 0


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
    # The runtime profile whose store this is, the PX4 origin the endpoints
    # above are projected into, and one capture record per endpoint (in the
    # order of pylons).
    profile: str = ""
    world_origin: OverviewOrigin = Field(default_factory=OverviewOrigin)
    captures: list[OverviewCapture] = Field(default_factory=list)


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
    stored_overview_profile: str = ""
    stored_overview_world_origin: OverviewOrigin = Field(default_factory=OverviewOrigin)
    stored_overview_capture: OverviewCapture | None = None
    stored_overview_degraded_reason: str | None = None
    overview_capture_max_age_s: float = OVERVIEW_CAPTURE_MAX_AGE_SECONDS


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


class DaemonStatusModel(BaseModel):
    """A part of the system daemon's ``flight_data`` status.

    The daemon owns this shape; fields it adds later are ignored rather than
    refused, so an older Runtime API keeps reading a newer daemon.
    """

    model_config = ConfigDict(extra="ignore", use_enum_values=True)


class FlightDataOpenFlight(DaemonStatusModel):
    """The open flight: from III boot (or the previous cut) to the next cut."""

    id: str
    dir: str | None = None
    # ISO 8601 UTC.
    started_at: str | None = None
    # iii_boot | cut | daemon_start
    start_reason: str | None = None
    armed: bool | None = None
    in_air: bool | None = None
    takeoffs: int = 0
    airborne_seconds: float = 0.0
    # Mission catalog ids run in the flight, in order.
    missions: list[str] = Field(default_factory=list)
    mission_active: bool | None = None
    mission_id: str | None = None
    custom_operation_active: bool | None = None
    gripper_closed: bool | None = None
    # What holds the flight open through a disarm: an active mission, or the
    # gripper closed on the cable during a custom operation.
    cut_hold: Literal["mission", "gripper_on_cable"] | None = None
    flown: bool | None = None


class FlightDataRecording(DaemonStatusModel):
    """The open flight's ``ros2 bag record``."""

    active: bool = False
    pid: int | None = None
    bag_dir: str | None = None
    size_bytes: int | None = None
    topic_count: int | None = None
    started_at: str | None = None
    error: str | None = None
    # Free space is below the storage's hard floor: no bag records (``error`` says why).
    blocked: bool = False


class FlightDataPx4Link(DaemonStatusModel):
    """The daemon's MAVSDK client of the PX4 link (``iii-px4-link.service``)."""

    connected: bool | None = None
    armed: bool | None = None
    in_air: bool | None = None
    landed_state: str | None = None
    error: str | None = None


class FlightDataPx4LogRequest(DaemonStatusModel):
    """A PX4 log download ``iii flight-data pull`` asked the daemon for."""

    id: str | None = None
    flights: list[str] = Field(default_factory=list)
    # queued | running | done | failed
    state: str | None = None
    detail: str | None = None
    # One per log: flight_id, file, size, state (queued, downloading, pulled,
    # on_px4, failed), error, pulled_as.
    files: list[dict[str, Any]] = Field(default_factory=list)
    done: int = 0
    total: int | None = None
    error: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


class FlightDataPx4SdCard(DaemonStatusModel):
    """PX4's log rotation, read at each listing."""

    # SDLOG_DIRS_MAX (0: no limit on day folders).
    dirs_max: int | None = None
    free_bytes: int | None = None
    total_bytes: int | None = None
    log_count: int | None = None
    listed_bytes: int | None = None
    error: str | None = None


class FlightDataPx4Log(DaemonStatusModel):
    """PX4's logs of the flights: listed at each cut, downloaded on request.

    PX4's SD card is the store: at each cut the daemon lists PX4's logs and
    notes each flight's log(s) as ``on_px4``; ``iii flight-data pull`` asks it
    to download them (``request``). ``blocking`` is true while a download (or
    a cancelled transfer PX4 still sends) runs: III's PX4 arming check then
    refuses arming, the daemon refuses boot, start, restart, shutdown and
    kill-session, and the Runtime API refuses a mission start, a PX4 parameter
    baseline apply and a flight controller reboot.
    """

    state: str = "unknown"
    blocking: bool = False
    file: str | None = None
    flight_id: str | None = None
    size_bytes: int | None = None
    # 0..1
    progress: float | None = None
    eta_seconds: float | None = None
    # Logs the flights list as still on PX4, and their size.
    pending_count: int | None = None
    pending_bytes: int | None = None
    # Logs PX4 no longer lists before they were pulled.
    missing_count: int | None = None
    # PX4 logs that ended outside every flight (never downloaded).
    unattributed_count: int | None = None
    request: FlightDataPx4LogRequest | None = None
    sd_card: FlightDataPx4SdCard | None = None
    # Logs still on PX4 that PX4's log rotation may delete at its next boot.
    at_risk: list[dict[str, Any]] = Field(default_factory=list)
    warning: str | None = None
    last_listed_at: str | None = None
    last_pulled: dict[str, Any] | None = None
    # engaged, acknowledged, ack_age_seconds, detail
    arming_lock: dict[str, Any] | None = None
    last_error: str | None = None
    detail: str | None = None


class FlightDataStorage(DaemonStatusModel):
    """The flight data storage and its retention.

    On the aircraft profiles retention never deletes a flight that was not
    pulled (``keeps_unpulled``); in ``sim`` only the size budget applies and
    ``min_free_bytes`` is None. Below ``hard_floor_bytes`` free no bag records
    (``recording_blocked``). ``warning`` (kind ``floor``, ``unpulled`` or
    ``low_space``) says what is short and what to do.
    """

    used_bytes: int | None = None
    # III_FLIGHT_DATA_MAX_BYTES
    budget_bytes: int | None = None
    # III_FLIGHT_DATA_MIN_FREE_BYTES (None: free space never deletes a flight)
    min_free_bytes: int | None = None
    free_bytes: int | None = None
    # III_FLIGHT_DATA_HARD_FLOOR_BYTES
    hard_floor_bytes: int | None = None
    keeps_unpulled: bool | None = None
    # Flights the limits would delete, kept because they were not pulled.
    unpulled_kept_count: int = 0
    unpulled_kept_bytes: int = 0
    recording_blocked: bool = False
    warning_kind: str | None = None
    warning: str | None = None


class FlightDataPx4Reboot(DaemonStatusModel):
    """The running or last flight controller reboot (``iii px4 reboot``).

    The daemon reboots PX4 through its PX4 link and follows it back. Its
    stages (``state``): ``sending`` (requested), ``rebooting`` (waiting for
    the link to drop), ``returning`` (link dropped, waiting for PX4's
    heartbeat), ``parameters`` (heartbeat back, waiting for PX4's
    parameters), then ``done`` or ``failed``; ``idle`` before the first one.
    While ``active`` the PX4 link's loss is the planned part of the reboot,
    not a fault. Each ``*_after_seconds`` is counted from the request.

    ``timeout_seconds`` and ``overdue`` are the Runtime API's: a reboot
    still active after ``timeout_seconds`` is overdue, and the link's loss is
    a fault again.
    """

    active: bool = False
    state: str = "idle"
    id: int | None = None
    # ISO 8601 UTC.
    requested_at: str | None = None
    forced: bool | None = None
    overridden: list[str] = Field(default_factory=list)
    # While active: since the request, at the daemon's status read.
    elapsed_seconds: float | None = None
    # Once finished: the whole reboot.
    seconds: float | None = None
    link_dropped_after_seconds: float | None = None
    heartbeat_after_seconds: float | None = None
    parameters_after_seconds: float | None = None
    # The clock keeper's check after the reboot (real, opti_track).
    clock: dict[str, Any] | None = None
    error: str | None = None
    detail: str | None = None
    timeout_seconds: float | None = None
    overdue: bool = False

    @property
    def planned_link_loss(self) -> bool:
        """The PX4 link's loss is the reboot's, not a fault."""
        return bool(self.active) and not self.overdue


class FlightDataStatus(DaemonStatusModel):
    """The system daemon's ``flight_data`` status object, as it reports it."""

    root: str | None = None
    profile: str | None = None
    flight: FlightDataOpenFlight | None = None
    recording: FlightDataRecording = Field(default_factory=FlightDataRecording)
    px4_link: FlightDataPx4Link = Field(default_factory=FlightDataPx4Link)
    px4_log: FlightDataPx4Log = Field(default_factory=FlightDataPx4Log)
    storage: FlightDataStorage = Field(default_factory=FlightDataStorage)
    # An older daemon without the reboot: idle.
    px4_reboot: FlightDataPx4Reboot = Field(default_factory=FlightDataPx4Reboot)


class FlightPx4Log(DaemonStatusModel):
    """A PX4 log of a flight (``flight.yaml`` ``px4_logs``)."""

    file: str
    size: int | None = None
    # on_px4 | downloading | pulled | missing (older daemons: pending, staged)
    state: str = "on_px4"
    # PX4's listed (last-written) time, ISO 8601 UTC.
    listed: str | None = None


class FlightSummary(ContractModel):
    """One flight in the runtime host's flight data tree.

    ``<root>/<profile>/<UTC date>/<flight id>/``, read from its
    ``flight.yaml``. ``open`` is the daemon's open flight; ``cut_off`` is a
    closed flight without an end (a daemon restart or power loss ended it).
    """

    id: str
    profile: str | None = None
    date: str | None = None
    path: str | None = None
    started_at: str | None = None
    start_reason: str | None = None
    ended_at: str | None = None
    end_reason: str | None = None
    open: bool = False
    cut_off: bool = False
    # False: no takeoff (listed, but not counted as a flight).
    flown: bool | None = None
    takeoffs: int = 0
    airborne_seconds: float = 0.0
    missions: list[str] = Field(default_factory=list)
    custom_operations: int = 0
    px4_logs: list[FlightPx4Log] = Field(default_factory=list)
    rosbag_size_bytes: int | None = None
    size_bytes: int | None = None


class FlightTimelineEvent(ContractModel):
    """One ``timeline.jsonl`` line: ``t``, ``event`` and the event's fields."""

    t: str | None = None
    event: str
    fields: dict[str, Any] = Field(default_factory=dict)


class FlightSegment(ContractModel):
    """A stretch of a flight derived from its timeline."""

    kind: Literal["ground", "airborne", "mission", "custom_operation"]
    label: str
    start: str | None = None
    # None: still running (open flight) or never ended in the timeline.
    end: str | None = None
    duration_seconds: float | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class FlightTimeline(ContractModel):
    flight: FlightSummary
    events: list[FlightTimelineEvent] = Field(default_factory=list)
    segments: list[FlightSegment] = Field(default_factory=list)
    # Lines of timeline.jsonl that could not be read.
    unreadable_lines: int = 0


class FlightDataDomainState(DomainMetadata):
    """The runtime host's flight data, owned by the system daemon.

    The daemon's ``flight_data`` status (the open flight, the recording, the
    PX4 link, the PX4 logs, the storage and the flight controller reboot) and
    the flights in ``flight-data/<profile>/`` read from the tree, newest first.
    """

    latest: dict[str, Any] = Field(default_factory=dict)
    root: str | None = None
    profile: str | None = None
    flight: FlightDataOpenFlight | None = None
    recording: FlightDataRecording | None = None
    px4_link: FlightDataPx4Link | None = None
    px4_log: FlightDataPx4Log | None = None
    storage: FlightDataStorage | None = None
    px4_reboot: FlightDataPx4Reboot | None = None
    # Newest first.
    flights: list[FlightSummary] = Field(default_factory=list)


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
    | FlightDataDomainState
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
    flight_data: FlightDataDomainState = Field(default_factory=FlightDataDomainState)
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
