"""Database schema. Geometry is stored in EPSG:4326; measurements are made in the workspace's metric CRS."""
import uuid
from datetime import date, datetime

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROLES = ("owner", "admin", "planner", "analyst", "editor", "viewer")
CATEGORIES = (
    "building", "road", "path", "park", "green", "water", "landuse", "school", "healthcare", "public_facility",
    "transit_stop", "public_space", "boundary", "tree", "custom", "population", "transit_route",
)


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSONB, list: JSONB, datetime: DateTime(timezone=True), uuid.UUID: UUID(as_uuid=True)}


def pk():
    return mapped_column(primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()"))


def fk(target: str, ondelete: str = "CASCADE", **kw):
    return mapped_column(ForeignKey(target, ondelete=ondelete), index=kw.pop("index", True), **kw)


def one_of(col: str, values) -> str:
    return f"{col} in ({', '.join(repr(v) for v in values)})"


class Stamped:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


# ——— identity
class User(Stamped, Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(Text)
    locale: Mapped[str] = mapped_column(String(8), default="en")
    units: Mapped[str] = mapped_column(String(8), default="metric")
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    # Two-step sign-in (twofactor.py). The secret is set once the person has shown a right code.
    totp_secret: Mapped[str | None] = mapped_column(String(255))
    totp_offered: Mapped[str | None] = mapped_column(String(255))
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)  # a code works once
    recovery_hashes: Mapped[list | None]


class UserSession(Base):
    __tablename__ = "user_sessions"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = fk("users.id")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_agent: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]


class Organization(Stamped, Base):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(120))
    default_locale: Mapped[str] = mapped_column(String(8), default="en")
    # Finished jobs, AI conversations and audit records older than this are removed by the worker.
    retention_days: Mapped[int] = mapped_column(Integer, default=365)


class Membership(Stamped, Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("org_id", "user_id"), CheckConstraint(one_of("role", ROLES), name="ck_membership_role"))
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = fk("organizations.id")
    user_id: Mapped[uuid.UUID] = fk("users.id")
    role: Mapped[str] = mapped_column(String(20))


class Invitation(Base):
    __tablename__ = "invitations"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = fk("organizations.id")
    email: Mapped[str] = mapped_column(String(254))
    role: Mapped[str] = mapped_column(String(20))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]
    accepted_at: Mapped[datetime | None]


# ——— workspaces
class Workspace(Stamped, Base):
    __tablename__ = "workspaces"
    __table_args__ = (CheckConstraint(one_of("visibility", ("org", "restricted")), name="ck_workspace_visibility"),)
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = fk("organizations.id")
    name: Mapped[str] = mapped_column(String(120))
    city: Mapped[str] = mapped_column(String(120))
    country: Mapped[str | None] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(Text)
    extent = mapped_column(Geometry("POLYGON", 4326, spatial_index=False), nullable=False)
    metric_srid: Mapped[int] = mapped_column(Integer)
    visibility: Mapped[str] = mapped_column(String(12), default="org")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")


class WorkspaceMember(Base):
    __tablename__ = "workspace_members"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"), CheckConstraint(one_of("role", ROLES[1:]), name="ck_wsmember_role"))
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    user_id: Mapped[uuid.UUID] = fk("users.id")
    role: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


# ——— geodata
class Dataset(Stamped, Base):
    __tablename__ = "datasets"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = fk("organizations.id")
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(30))  # one of CATEGORIES, or "mixed"
    provider: Mapped[str | None] = mapped_column(String(200))
    source_url: Mapped[str | None] = mapped_column(String(500))
    license: Mapped[str | None] = mapped_column(String(200))
    attribution: Mapped[str | None] = mapped_column(String(300))
    scale_note: Mapped[str | None] = mapped_column(String(300))
    limitations: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(String(12), default="imported")  # imported | manual
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    active_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="SET NULL", use_alter=True, name="fk_dataset_active_version"), index=True)
    created_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")


class DatasetVersion(Base):
    __tablename__ = "dataset_versions"
    __table_args__ = (UniqueConstraint("dataset_id", "number"),)
    id: Mapped[uuid.UUID] = pk()
    dataset_id: Mapped[uuid.UUID] = fk("datasets.id")
    number: Mapped[int] = mapped_column(Integer)
    observed_on: Mapped[date | None] = mapped_column(Date)  # the date the data describes
    file_name: Mapped[str | None] = mapped_column(String(255))
    file_sha256: Mapped[str | None] = mapped_column(String(64))
    source_srid: Mapped[int | None] = mapped_column(Integer)
    feature_count: Mapped[int] = mapped_column(Integer, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, default=0)
    repaired_count: Mapped[int] = mapped_column(Integer, default=0)
    geometry_types: Mapped[list] = mapped_column(default=list)
    attributes: Mapped[list] = mapped_column(default=list)  # [{name, type, filled}]
    bbox: Mapped[list | None]
    made_from: Mapped[uuid.UUID | None] = fk("dataset_versions.id", "SET NULL")  # a corrected copy of this version, see quality.py
    corrections: Mapped[dict | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")


class QualityReport(Base):
    """One check of one version of a dataset. Reports are kept, so that versions can be compared."""
    __tablename__ = "quality_reports"
    __table_args__ = (Index("ix_quality_dataset", "dataset_id", "created_at"),)
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    dataset_id: Mapped[uuid.UUID] = fk("datasets.id", index=False)
    version_id: Mapped[uuid.UUID | None] = fk("dataset_versions.id", "SET NULL")  # empty when a version of drawn objects was replaced
    version_number: Mapped[int | None] = mapped_column(Integer)
    job_id: Mapped[uuid.UUID | None] = fk("jobs.id", "SET NULL")
    status: Mapped[str] = mapped_column(String(12), default="queued")
    rules: Mapped[str | None] = mapped_column(String(12))
    objects: Mapped[int | None] = mapped_column(Integer)
    clean: Mapped[int | None] = mapped_column(Integer)  # objects without errors and warnings
    errors: Mapped[int | None] = mapped_column(Integer)
    warnings: Mapped[int | None] = mapped_column(Integer)
    summary: Mapped[dict | None]
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


class QualityIssue(Base):
    __tablename__ = "quality_issues"
    __table_args__ = (Index("ix_quality_issues_report", "report_id", "code", "id"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    report_id: Mapped[uuid.UUID] = fk("quality_reports.id", index=False)
    code: Mapped[str] = mapped_column(String(40))
    feature_id: Mapped[uuid.UUID | None] = fk("features.id")
    detail: Mapped[str | None] = mapped_column(String(300))


class Feature(Base):
    __tablename__ = "features"
    __table_args__ = (
        Index("ix_features_geom", "geom", postgresql_using="gist"),
        Index("ix_features_version_category", "version_id", "category"),
        Index("ix_features_name_trgm", "name", postgresql_using="gin", postgresql_ops={"name": "gin_trgm_ops"}),
        Index("ix_features_copied_from", "copied_from", postgresql_where=text("copied_from is not null")),
        CheckConstraint(one_of("category", CATEGORIES), name="ck_feature_category"),
        CheckConstraint("ST_IsValid(geom)", name="ck_feature_valid"),
    )
    id: Mapped[uuid.UUID] = pk()
    version_id: Mapped[uuid.UUID] = fk("dataset_versions.id", index=False)
    category: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str | None] = mapped_column(String(80))  # subtype taken from the source, e.g. "residential"
    name: Mapped[str | None] = mapped_column(String(300))
    source_ref: Mapped[str | None] = mapped_column(String(120), index=True)  # stable id in the source, e.g. "way/123"
    props: Mapped[dict] = mapped_column(default=dict)
    origin: Mapped[str] = mapped_column(String(12), default="imported")
    copied_from: Mapped[uuid.UUID | None]  # the same object in the version that this one was corrected or copied from
    geom = mapped_column(Geometry("GEOMETRY", 4326, spatial_index=False), nullable=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL", index=False)


class TileCache(Base):
    """Ready map tiles that were slow to draw. A version never changes, so a tile is right for as long as its version exists.
    Not written to the transaction log: after a crash the table is empty and fills itself again."""
    __tablename__ = "tile_cache"
    __table_args__ = {"prefixes": ["UNLOGGED"]}
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dataset_versions.id", ondelete="CASCADE"), primary_key=True)
    category: Mapped[str] = mapped_column(String(30), primary_key=True)
    z: Mapped[int] = mapped_column(Integer, primary_key=True)
    x: Mapped[int] = mapped_column(Integer, primary_key=True)
    y: Mapped[int] = mapped_column(Integer, primary_key=True)
    rules: Mapped[int] = mapped_column(Integer)  # TILE_RULES of the code that drew it
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ImportError_(Base):
    __tablename__ = "import_errors"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[uuid.UUID] = fk("jobs.id")
    row_number: Mapped[int | None] = mapped_column(Integer)
    severity: Mapped[str] = mapped_column(String(10))  # rejected | repaired | notice
    code: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str | None] = mapped_column(Text)


class Layer(Stamped, Base):
    __tablename__ = "layers"
    __table_args__ = (
        CheckConstraint("opacity between 0 and 1", name="ck_layer_opacity"),
        CheckConstraint("min_zoom between 0 and 24 and max_zoom between 0 and 24 and min_zoom < max_zoom", name="ck_layer_zoom"),
    )
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    dataset_id: Mapped[uuid.UUID | None] = fk("datasets.id")
    run_id: Mapped[uuid.UUID | None] = fk("analysis_runs.id")
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    group: Mapped[str] = mapped_column(String(20), default="custom")  # urban | mobility | environment | custom
    category: Mapped[str | None] = mapped_column(String(30))
    style: Mapped[dict] = mapped_column(default=dict)
    visible: Mapped[bool] = mapped_column(Boolean, default=True)
    opacity: Mapped[float] = mapped_column(Float, default=1.0)
    position: Mapped[int] = mapped_column(Integer, default=0)
    min_zoom: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    max_zoom: Mapped[float] = mapped_column(Float, default=24, server_default="24")
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")  # grows with every edit of the settings
    updated_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL", index=False)


class LayerSet(Stamped, Base):
    """A saved configuration of all layers: order, visibility, styles, filters."""
    __tablename__ = "layer_sets"
    __table_args__ = (UniqueConstraint("workspace_id", "name"),)
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    layers: Mapped[list] = mapped_column(default=list)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    created_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")


class MapView(Base):
    __tablename__ = "map_views"
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    name: Mapped[str] = mapped_column(String(120))
    state: Mapped[dict] = mapped_column(default=dict)
    created_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


# ——— work
class Job(Base):
    """The queue. Workers claim rows with FOR UPDATE SKIP LOCKED."""
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_queue", "status", "created_at"),)
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = fk("organizations.id")
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    kind: Mapped[str] = mapped_column(String(20))  # import | demo | analysis | report | mission | quality | correction
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued | running | succeeded | failed
    progress: Mapped[int] = mapped_column(Integer, default=0)
    step: Mapped[str | None] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(default=dict)
    result: Mapped[dict | None]
    error_code: Mapped[str | None] = mapped_column(String(60))
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    leased_until: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


SCENARIO_STATUS = ("draft", "review", "approved", "archived")


class Scenario(Stamped, Base):
    __tablename__ = "scenarios"
    __table_args__ = (CheckConstraint(one_of("status", SCENARIO_STATUS), name="ck_scenario_status"),)
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    copied_from: Mapped[uuid.UUID | None] = fk("scenarios.id", "SET NULL")
    status: Mapped[str] = mapped_column(String(12), default="draft", server_default="draft")
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")  # grows with every change of the content
    created_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")


class ScenarioVersion(Base):
    """The highest number is the draft while saved_at is null. A saved version never changes."""
    __tablename__ = "scenario_versions"
    __table_args__ = (UniqueConstraint("scenario_id", "number"),)
    id: Mapped[uuid.UUID] = pk()
    scenario_id: Mapped[uuid.UUID] = fk("scenarios.id")
    number: Mapped[int] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(String(300))
    baseline: Mapped[dict | None]  # {dataset_id: version_id} fixed when the version is saved
    saved_at: Mapped[datetime | None]
    saved_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ScenarioChange(Base):
    __tablename__ = "scenario_changes"
    __table_args__ = (
        CheckConstraint(one_of("op", ("add", "modify", "remove")), name="ck_change_op"),
        CheckConstraint("(op = 'add') = (target_ref is null)", name="ck_change_target"),
        CheckConstraint("op = 'remove' or geom is not null", name="ck_change_geom"),
        CheckConstraint("geom is null or ST_IsValid(geom)", name="ck_change_valid"),
        UniqueConstraint("version_id", "key", name="uq_change_key"),
        Index("uq_change_target", "version_id", "target_ref", unique=True, postgresql_where=text("target_ref is not null")),  # one change for one object
    )
    id: Mapped[uuid.UUID] = pk()
    version_id: Mapped[uuid.UUID] = fk("scenario_versions.id")
    op: Mapped[str] = mapped_column(String(10))
    category: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str | None] = mapped_column(String(80))
    name: Mapped[str | None] = mapped_column(String(300))
    props: Mapped[dict] = mapped_column(default=dict)
    target_ref: Mapped[uuid.UUID | None] = mapped_column(index=True)  # features.id of the baseline object
    geom = mapped_column(Geometry("GEOMETRY", 4326, spatial_index=False))
    warnings: Mapped[list] = mapped_column(default=list)
    key: Mapped[uuid.UUID] = mapped_column(default=uuid.uuid4, server_default=text("gen_random_uuid()"))  # the same in every version that holds a copy
    original: Mapped[dict | None]  # {name, kind, category, props, geometry} of the object as it was when the change was made
    created_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL", index=False)
    updated_at: Mapped[datetime | None]


class ScenarioEvent(Base):
    """The history of a scenario. Events of the open draft that carry before and after can be undone."""
    __tablename__ = "scenario_events"
    __table_args__ = (Index("ix_scenario_events_scenario", "scenario_id", "id"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    scenario_id: Mapped[uuid.UUID] = fk("scenarios.id", index=False)
    version_id: Mapped[uuid.UUID | None] = fk("scenario_versions.id")
    user_id: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")
    action: Mapped[str] = mapped_column(String(20))
    key: Mapped[uuid.UUID | None]  # the change it is about
    before: Mapped[dict | None]
    after: Mapped[dict | None]
    data: Mapped[dict] = mapped_column(default=dict)
    undone: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    closed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))  # undone, and then something else was done: no way back to it
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"
    __table_args__ = (Index("ix_runs_ws_created", "workspace_id", "created_at"),)
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id", index=False)
    kind: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(12), default="queued")
    job_id: Mapped[uuid.UUID | None] = fk("jobs.id", "SET NULL")
    scenario_version_id: Mapped[uuid.UUID | None] = fk("scenario_versions.id")
    params: Mapped[dict] = mapped_column(default=dict)
    method_version: Mapped[str] = mapped_column(String(20), default="1")
    result: Mapped[dict | None]  # metrics, tables, limitations, completeness, area
    geo: Mapped[dict | None]  # FeatureCollection for the map
    sources: Mapped[list] = mapped_column(default=list)  # dataset versions used
    error_code: Mapped[str | None] = mapped_column(String(60))
    error: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Report(Stamped, Base):
    __tablename__ = "reports"
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(200))
    locale: Mapped[str] = mapped_column(String(8), default="en")
    status: Mapped[str] = mapped_column(String(12), default="queued")
    job_id: Mapped[uuid.UUID | None] = fk("jobs.id", "SET NULL")
    params: Mapped[dict] = mapped_column(default=dict)
    content: Mapped[dict | None]
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")


# ——— AI
class Conversation(Stamped, Base):
    __tablename__ = "ai_conversations"
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    user_id: Mapped[uuid.UUID] = fk("users.id")
    title: Mapped[str] = mapped_column(String(200))


class Message(Base):
    __tablename__ = "ai_messages"
    id: Mapped[uuid.UUID] = pk()
    conversation_id: Mapped[uuid.UUID] = fk("ai_conversations.id")
    role: Mapped[str] = mapped_column(String(12))
    text: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict | None]  # claims, tool calls, provider
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AgentExecution(Base):
    __tablename__ = "agent_executions"
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    job_id: Mapped[uuid.UUID | None] = fk("jobs.id")
    message_id: Mapped[uuid.UUID | None] = fk("ai_messages.id")
    agent: Mapped[str] = mapped_column(String(40))
    prompt_version: Mapped[str] = mapped_column(String(20), default="1")
    status: Mapped[str] = mapped_column(String(12))
    input: Mapped[dict] = mapped_column(default=dict)
    output: Mapped[dict | None]
    error: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AgentToolCall(Base):
    __tablename__ = "agent_tool_calls"
    id: Mapped[uuid.UUID] = pk()
    execution_id: Mapped[uuid.UUID] = fk("agent_executions.id")
    tool: Mapped[str] = mapped_column(String(40))
    arguments: Mapped[dict] = mapped_column(default=dict)
    ok: Mapped[bool] = mapped_column(Boolean)
    error_code: Mapped[str | None] = mapped_column(String(60))
    run_id: Mapped[uuid.UUID | None] = fk("analysis_runs.id", "SET NULL")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AIUsage(Base):
    __tablename__ = "ai_usage"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = fk("organizations.id")
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    provider: Mapped[str] = mapped_column(String(30))
    model: Mapped[str] = mapped_column(String(80))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


# ——— collaboration and system
class Comment(Base):
    __tablename__ = "comments"
    id: Mapped[uuid.UUID] = pk()
    workspace_id: Mapped[uuid.UUID] = fk("workspaces.id")
    subject_type: Mapped[str] = mapped_column(String(20))  # workspace | feature | scenario | report | dataset
    subject_id: Mapped[uuid.UUID] = mapped_column(index=True)
    body: Mapped[str] = mapped_column(Text)
    author_id: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = fk("users.id")
    org_id: Mapped[uuid.UUID] = fk("organizations.id")
    workspace_id: Mapped[uuid.UUID | None] = fk("workspaces.id")
    code: Mapped[str] = mapped_column(String(40))
    data: Mapped[dict] = mapped_column(default=dict)
    read_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_org_created", "org_id", "created_at"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    org_id: Mapped[uuid.UUID | None] = fk("organizations.id", index=False)
    workspace_id: Mapped[uuid.UUID | None] = fk("workspaces.id", "SET NULL")
    user_id: Mapped[uuid.UUID | None] = fk("users.id", "SET NULL")
    action: Mapped[str] = mapped_column(String(60))
    subject_type: Mapped[str | None] = mapped_column(String(30))
    subject_id: Mapped[str | None] = mapped_column(String(60))
    data: Mapped[dict] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SystemEvent(Base):
    """Security and reliability record of the server: sign-ins, refused requests, unexpected errors. Holds no passwords, codes or request bodies."""
    __tablename__ = "system_events"
    __table_args__ = (Index("ix_system_events_kind", "kind", "created_at"), Index("ix_system_events_user", "user_id", "created_at"))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(40))
    user_id: Mapped[uuid.UUID | None] = fk("users.id", index=False)
    ip: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(20))
    data: Mapped[dict] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class BackupRun(Base):
    __tablename__ = "backup_runs"
    id: Mapped[uuid.UUID] = pk()
    status: Mapped[str] = mapped_column(String(12), default="running")  # running | succeeded | failed
    file_name: Mapped[str | None] = mapped_column(String(200))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(String(64))
    files: Mapped[int | None] = mapped_column(Integer)  # uploaded files inside
    rows: Mapped[int | None] = mapped_column(BigInteger)
    copied: Mapped[bool | None] = mapped_column(Boolean)  # null: no second place is set
    error: Mapped[str | None] = mapped_column(String(300))
    started_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    finished_at: Mapped[datetime | None]
    checked_at: Mapped[datetime | None]
    check_ok: Mapped[bool | None] = mapped_column(Boolean)
    check_detail: Mapped[str | None] = mapped_column(String(300))


class RateBucket(Base):
    __tablename__ = "rate_buckets"
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    window: Mapped[datetime] = mapped_column(primary_key=True)
    hits: Mapped[int] = mapped_column(Integer, default=0)
