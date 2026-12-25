"""AI Copilot and agent missions."""
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter
from pydantic import Field, StringConstraints, TypeAdapter, ValidationError
from sqlalchemy import select

from .. import jobs, ratelimit
from ..access import WS, Ctx
from ..ai import agents, copilot, providers, tools
from ..analytics.core import AreaSpec
from ..config import settings
from ..errors import AtlasError, not_found
from ..geo.effective import resolve_area
from ..models import AgentExecution, AgentToolCall, Conversation, Job, Message, User
from .analysis import _scenario_of
from .common import Body, Limit, Offset, iso, page
from .data import show_job

router = APIRouter(prefix="/workspaces/{workspace_id}/ai", tags=["ai"])
_area = TypeAdapter(AreaSpec)


class Focus(Body):
    """What is chosen on the screen when the question is asked."""
    area: dict | None = None
    scenario_version_id: uuid.UUID | None = None


class Question(Body):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=2000)]
    focus: Focus = Focus()


class NewMission(Body):
    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
    minutes: Annotated[int, Field(ge=3, le=45)] = 10
    focus: Focus = Focus()


def _focus(ctx: Ctx, f: Focus) -> dict | None:
    _scenario_of(ctx, f.scenario_version_id)
    if not f.area or f.area.get("type") == "workspace":
        return None
    try:
        area = _area.validate_python(f.area).model_dump(mode="json")
    except ValidationError:
        raise AtlasError("validation_error", "The selected area is not valid", 422) from None
    resolve_area(ctx.db, ctx.workspace, area)
    return area


def show_message(m: Message) -> dict:
    return {"id": str(m.id), "role": m.role, "text": m.text, "evidence": m.evidence, "created_at": iso(m.created_at)}


def show_conversation(c: Conversation) -> dict:
    return {"id": str(c.id), "title": c.title, "created_at": iso(c.created_at), "updated_at": iso(c.updated_at)}


def _own(ctx: Ctx, conversation_id: uuid.UUID) -> Conversation:
    c = ctx.get(Conversation, conversation_id)
    if c.user_id != ctx.user.id:  # conversations are private to the person who started them
        raise not_found("Conversation")
    return c


@router.get("/status")
def status(ctx: WS()):
    i = ctx.locale == "ru"
    return {"provider": settings().ai_provider, "model": settings().ai_model if providers.configured() else None, "examples": copilot.EXAMPLES[ctx.locale],
            "tools": [{"name": t.name, "description": t.description} for t in tools.TOOLS.values()],
            "agents": [{"key": a.key, "name": a.name[i], "role": a.role[i], "tools": sorted(a.tools), "max_calls": a.max_calls, "version": a.version, "output": a.output.model_json_schema()} for a in agents.AGENTS.values()]}


@router.get("/conversations")
def conversations(ctx: WS(), limit: Limit = 50, offset: Offset = 0):
    q = select(Conversation).where(Conversation.workspace_id == ctx.workspace.id, Conversation.user_id == ctx.user.id).order_by(Conversation.updated_at.desc())
    return page(ctx.db, q, limit, offset, lambda r: show_conversation(r[0]))


@router.get("/conversations/{conversation_id}")
def conversation(conversation_id: uuid.UUID, ctx: WS()):
    c = _own(ctx, conversation_id)
    return show_conversation(c) | {"messages": [show_message(m) for m in ctx.db.scalars(select(Message).where(Message.conversation_id == c.id).order_by(Message.created_at, Message.role.desc()))]}


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: uuid.UUID, ctx: WS()):
    ctx.db.delete(_own(ctx, conversation_id))


@router.post("/ask", status_code=201)
def ask_new(body: Question, ctx: WS("ai.use")):
    c = Conversation(workspace_id=ctx.workspace.id, user_id=ctx.user.id, title=body.text[:200])
    ctx.db.add(c)
    ctx.db.flush()
    return {"conversation": show_conversation(c), "message": _answer(ctx, c, body)}


@router.post("/conversations/{conversation_id}/ask", status_code=201)
def ask_more(conversation_id: uuid.UUID, body: Question, ctx: WS("ai.use")):
    c = _own(ctx, conversation_id)
    return {"conversation": show_conversation(c), "message": _answer(ctx, c, body)}


def _answer(ctx: Ctx, c: Conversation, body: Question) -> dict:
    ratelimit.hit("ai", str(ctx.user.id))
    area = _focus(ctx, body.focus)
    m = copilot.ask(ctx.db, ctx.workspace, c, body.text, ctx.locale, area, body.focus.scenario_version_id)
    c.updated_at = datetime.now(UTC)
    ctx.audit("ai.asked", c)
    ctx.db.flush()
    return show_message(m)


# ——— missions: several agents work on one goal and leave a checked report
@router.post("/missions", status_code=202)
def start_mission(body: NewMission, ctx: WS("ai.use")):
    ctx.need("report.write")
    ratelimit.hit("ai", str(ctx.user.id))
    area = _focus(ctx, body.focus)
    job = jobs.enqueue(ctx.db, ctx.workspace, "mission", {"goal": body.goal, "minutes": body.minutes, "area": area, "locale": ctx.locale,
                                                          "scenario_version_id": str(body.focus.scenario_version_id) if body.focus.scenario_version_id else None}, ctx.user.id)
    ctx.audit("mission.started", job, name=body.goal[:120])
    return show_job(job)


@router.get("/missions")
def missions(ctx: WS(), limit: Limit = 20, offset: Offset = 0):
    q = select(Job, User.name.label("author")).outerjoin(User, User.id == Job.created_by).where(Job.workspace_id == ctx.workspace.id, Job.kind == "mission").order_by(Job.created_at.desc())
    return page(ctx.db, q, limit, offset, lambda r: show_job(*r))


@router.get("/missions/{job_id}")
def mission(job_id: uuid.UUID, ctx: WS()):
    """The mission with everything each agent received, called and returned."""
    j = ctx.get(Job, job_id, "Mission")
    found = ctx.db.scalars(select(AgentExecution).where(AgentExecution.job_id == j.id).order_by(AgentExecution.position)).all()
    calls: dict = {}
    for c in ctx.db.scalars(select(AgentToolCall).where(AgentToolCall.execution_id.in_([e.id for e in found])).order_by(AgentToolCall.created_at)):
        calls.setdefault(c.execution_id, []).append({"tool": c.tool, "arguments": c.arguments, "ok": c.ok, "error_code": c.error_code, "run_id": str(c.run_id) if c.run_id else None, "duration_ms": c.duration_ms})
    i = ctx.locale == "ru"
    return show_job(j) | {"executions": [{"id": str(e.id), "agent": e.agent, "name": agents.AGENTS[e.agent].name[i] if e.agent in agents.AGENTS else e.agent, "role": agents.AGENTS[e.agent].role[i] if e.agent in agents.AGENTS else "",
                                          "version": e.prompt_version, "status": e.status, "input": e.input, "output": e.output, "error": e.error, "duration_ms": e.duration_ms, "calls": calls.get(e.id, [])} for e in found]}
