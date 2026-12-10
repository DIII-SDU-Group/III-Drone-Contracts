"""Configuration manifest and snapshot contracts."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
import hashlib
from typing import Any, Literal

from pydantic import Field, model_validator

from .envelopes import ContractModel, utc_now


class ParameterValueType(str, Enum):
    BOOL = "bool"
    INTEGER = "integer"
    FLOAT = "float"
    STRING = "string"
    STRING_ARRAY = "string_array"
    INTEGER_ARRAY = "integer_array"
    FLOAT_ARRAY = "float_array"
    BOOL_ARRAY = "bool_array"


class RestartRequired(str, Enum):
    NONE = "none"
    NODE = "node"
    RUNTIME = "runtime"


class ParameterConstraint(ContractModel):
    minimum: float | int | None = None
    maximum: float | int | None = None
    step: float | int | None = None
    minimum_expression: str | None = None
    maximum_expression: str | None = None
    step_expression: str | None = None
    choices: list[Any] | None = None
    regex: str | None = None
    unit: str | None = None


class ParameterDefinition(ContractModel):
    node_id: str
    group_id: str
    name: str
    value_type: ParameterValueType
    current_value: Any
    active_value: Any | None = None
    persisted_value: Any | None = None
    loaded_value: Any | None = None
    default_value: Any | None = None
    description: str | None = None
    constraints: ParameterConstraint | None = None
    restart_required: RestartRequired = RestartRequired.NONE
    readonly: bool = False
    constant: bool = False
    apply_allowed: bool = False
    apply_rejection_reasons: list[str] = Field(default_factory=list)
    reference: str | None = None


class ParameterGroup(ContractModel):
    group_id: str
    label: str
    node_id: str
    description: str | None = None
    parameters: list[ParameterDefinition] = Field(default_factory=list)


class ParameterNode(ContractModel):
    node_id: str
    label: str
    groups: list[ParameterGroup] = Field(default_factory=list)


class SnapshotSummary(ContractModel):
    snapshot_id: str
    label: str
    created_at: datetime | None = None
    is_default: bool = False
    is_loaded: bool = False


class ConfigurationStatus(ContractModel):
    configuration_server_available: bool = False
    pending_edits: bool = False
    unsaved: bool = False
    non_default: bool = False
    loaded_snapshot_id: str | None = None
    default_snapshot_id: str | None = None
    pending_restart: bool = False
    pending_constant_names: list[str] = Field(default_factory=list)
    pending_boot_values: dict[str, Any] = Field(default_factory=dict)
    tuning_session_id: str | None = None
    tuning_baseline_id: str | None = None
    tuning_target_id: str | None = None
    tuning_runtime_profile: str | None = None
    tuning_release_id: str | None = None
    tuning_workspace_id: str | None = None
    tuning_manifest_id: str | None = None
    tuning_revision: int = 0
    tuning_journal_sequence: int = 0
    tuning_journal_checksum: str | None = None
    tuning_created_at: datetime | None = None
    tuning_updated_at: datetime | None = None
    configuration_divergent: bool = False
    divergent_observations: dict[str, Any] = Field(default_factory=dict)
    mirror_state: Literal["not-required", "degraded", "current"] = "not-required"
    mirror_ack_revision: int | None = None
    mirror_ack_sequence: int | None = None
    mirror_ack_checksum: str | None = None
    mirror_error: str | None = None
    badges: list[Literal["Pending edits", "Unsaved", "Non-default", "Restart required"]] = Field(default_factory=list)

    @model_validator(mode="after")
    def encode_badge_precedence(self):
        badges: list[str] = []
        if self.pending_edits:
            badges.append("Pending edits")
        if self.pending_restart:
            badges.append("Restart required")
        if self.unsaved:
            badges.append("Unsaved")
        elif self.non_default:
            badges.append("Non-default")
        self.badges = badges
        return self


class ConfigurationManifest(ContractModel):
    nodes: list[ParameterNode] = Field(default_factory=list)
    loaded_snapshot: SnapshotSummary | None = None
    default_snapshot: SnapshotSummary | None = None
    available_snapshots: list[SnapshotSummary] = Field(default_factory=list)
    status: ConfigurationStatus = Field(default_factory=ConfigurationStatus)
    generated_at: datetime = Field(default_factory=utc_now)


class ParameterEdit(ContractModel):
    node_id: str
    name: str
    value: Any


class ParameterApplyResult(ContractModel):
    node_id: str
    name: str
    success: bool
    message: str | None = None
    applied_value: Any | None = None
    persisted_value: Any | None = None
    restart_required: RestartRequired = RestartRequired.NONE


class ConfigurationApplyRequest(ContractModel):
    edits: list[ParameterEdit]
    request_id: str | None = None
    expected_revision: int | None = Field(default=None, ge=0)
    operator_id: str | None = None


class ConfigurationApplyResponse(ContractModel):
    ok: bool
    results: list[ParameterApplyResult]
    status: ConfigurationStatus = Field(default_factory=ConfigurationStatus)
    session_id: str | None = None
    transaction_id: str | None = None
    revision: int | None = None
    transaction_status: str | None = None
    idempotent_replay: bool = False


class SnapshotSaveRequest(ContractModel):
    label: str
    overwrite_snapshot_id: str | None = None


class SnapshotLoadRequest(ContractModel):
    snapshot_id: str


class SnapshotDownloadRequest(ContractModel):
    snapshot_id: str


class SnapshotSetDefaultRequest(ContractModel):
    snapshot_id: str


class SnapshotOperationResponse(ContractModel):
    ok: bool
    snapshot: SnapshotSummary | None = None
    status: ConfigurationStatus = Field(default_factory=ConfigurationStatus)
    message: str | None = None


LIVING_SET_RUNTIME_PROFILES = ("hil", "opti_track", "real", "sim")


class ConfigurationLivingSet(ContractModel):
    """One parameter set of a runtime profile's living tree, read-only.

    ``GET /cli/configuration/living-set`` answers it from the runtime host's
    disk, so it works for any runtime profile (not only the one the
    configuration server runs) and while the system is stopped. ``reference``
    is the set that was read: the profile's active set unless the request
    named one. ``sets`` lists every set of the profile (``tracked/...`` and
    ``snapshots/...``). ``exists`` is False when the profile has no living
    tree yet; ``content`` is then None.
    """

    runtime_profile: Literal["hil", "opti_track", "real", "sim"]
    host_profile: str | None = None
    exists: bool
    active_set: str
    default_set: str = "tracked/default.yaml"
    sets: list[str] = Field(default_factory=list)
    reference: str
    content: str | None = None
    content_sha256: str | None = None
    detail: str | None = None

    @model_validator(mode="after")
    def content_is_identified(self):
        if self.content is None:
            if self.content_sha256 is not None:
                raise ValueError("a living set without content has no content hash")
            return self
        digest = hashlib.sha256(self.content.encode("utf-8")).hexdigest()
        if self.content_sha256 != digest:
            raise ValueError("living set content does not match its SHA-256")
        return self
