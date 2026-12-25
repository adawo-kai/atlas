"""Ten agents that work on one task together. An agent is a role with typed input and output, a list of tools it may call and a
limit on calls. The work is deterministic: an agent chooses among approved tools by rules, and every execution is stored.

A mission runs: orchestrator -> geo data -> data quality -> the specialists it chose -> report writer -> quality assurance.
"""
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from .. import texts
from ..config import settings
from ..errors import AtlasError
from ..models import AgentExecution, AnalysisRun, Job, Report, Workspace
from ..reports import build as reports
from . import tools
from .copilot import log_calls, unverified_numbers
from .narrate import claims

Specialist = Literal["urban_planning", "mobility", "environmental", "scenario", "historical"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Goal(Strict):
    goal: str = Field(min_length=3, max_length=500)
    minutes: int = Field(10, ge=3, le=45)


class Plan(Strict):
    specialists: list[Specialist]
    reason: str


class Inventory(Strict):
    datasets: int
    objects: int
    areas: list[str]
    names: list[str]


class Quality(Strict):
    checked: int
    with_issues: int
    issues: list[dict]
    categories_present: list[str]


class Finding(Strict):
    run_ids: list[str]
    statements: list[str]
    not_done: list[dict]


class Draft(Strict):
    report_id: str
    title: str
    statements: int


class Check(Strict):
    name: str
    passed: bool
    detail: str


class Verdict(Strict):
    passed: bool
    checks: list[Check]


@dataclass(frozen=True)
class Agent:
    key: str
    name: tuple[str, str]
    role: tuple[str, str]
    output: type[BaseModel]
    tools: frozenset[str]
    run: Callable
    max_calls: int = 6
    version: str = "1.0"


@dataclass
class Mission:
    db: Session
    ws: Workspace
    job: Job
    goal: Goal
    lang: str
    area: dict | None
    scenario: uuid.UUID | None
    done: dict[str, BaseModel]
    runs: list[AnalysisRun]


class Hands:
    """What an agent gets: its approved tools and nothing else."""

    def __init__(self, agent: Agent, m: Mission):
        self.agent = agent
        self.ctx = tools.ToolContext(m.db, m.ws, m.lang, m.job.created_by, m.area, m.scenario, m.job.id)
        self.failed: list[dict] = []

    def use(self, tool: str, **arguments) -> dict | None:
        ok, out = tools.call(self.ctx, tool, arguments, set(self.agent.tools), min(self.agent.max_calls, settings().ai_max_tool_calls))
        if not ok:
            self.failed.append({"tool": tool, "code": out["error"], "message": out["message"]})
        return out if ok else None

    def finding(self, m: Mission) -> Finding:
        m.runs.extend(self.ctx.runs)
        return Finding(run_ids=[str(r.id) for r in self.ctx.runs], statements=[c["text"] for r in self.ctx.runs for c in claims(r, m.lang)], not_done=self.failed)


TOPICS = {
    "environmental": r"(green|park|tree|water|environment|climate|зелен|парк|дерев|вод|эколог|сред)",
    "mobility": r"(walk|access|mobil|street|transport|stop|reach|route|15.?min|пешк|доступ|мобильн|улиц|транспорт|останов|дойти)",
    "urban_planning": r"(densit|building|land|urban|district|develop|плотност|застро|здани|земл|район|развит)",
    "scenario": r"(scenario|proposal|what if|plan\b|сценар|предлож|что если)",
    "historical": r"(chang|histor|since|before|over time|измен|истор|раньше|с 20\d\d|динамик)",
}


def _orchestrator(m: Mission, h: Hands) -> Plan:
    text = m.goal.goal.casefold().replace("ё", "е")
    chosen = [k for k, rx in TOPICS.items() if re.search(rx, text)]
    reason = "topics named in the goal"
    if not chosen:
        chosen, reason = ["urban_planning", "environmental", "mobility"], "no topic named, so the general set is used"
    if m.scenario and "scenario" not in chosen:
        chosen.append("scenario")
        reason += "; a scenario is attached"
    return Plan(specialists=chosen, reason=reason)


def _geo_data(m: Mission, h: Hands) -> Inventory:
    data = h.use("list_datasets") or {"datasets": []}
    areas = h.use("list_areas") or {"areas": []}
    if not data["datasets"]:
        raise AtlasError("no_data", "The workspace has no data yet", 422)
    return Inventory(datasets=len(data["datasets"]), objects=sum(d["objects"] for d in data["datasets"]), areas=[a["name"] for a in areas["areas"]][:50], names=[d["name"] for d in data["datasets"]][:50])


def _data_quality(m: Mission, h: Hands) -> Quality:
    out = h.use("data_quality") or {"datasets": [], "categories_present": []}
    bad = [d for d in out["datasets"] if d["issues"]]
    return Quality(checked=len(out["datasets"]), with_issues=len(bad), categories_present=out["categories_present"], issues=[{"dataset": d["dataset"], **i} for d in bad for i in d["issues"]][:100])


def _here(m: Mission) -> str | None:
    return "selected" if m.area else None


def _urban(m: Mission, h: Hands) -> Finding:
    h.use("analyse_area", kind="building_density", area=_here(m))
    h.use("analyse_area", kind="land_use", area=_here(m))
    return h.finding(m)


def _mobility(m: Mission, h: Hands) -> Finding:
    h.use("analyse_area", kind="network_check", area=_here(m))
    h.use("analyse_area", kind="accessibility", area=_here(m), minutes=m.goal.minutes)
    return h.finding(m)


def _environment(m: Mission, h: Hands) -> Finding:
    h.use("analyse_area", kind="green_space", area=_here(m))
    h.use("service_coverage", category="park", area=_here(m), minutes=m.goal.minutes)
    return h.finding(m)


def _scenario(m: Mission, h: Hands) -> Finding:
    h.use("compare_scenario", minutes=m.goal.minutes)
    return h.finding(m)


def _historical(m: Mission, h: Hands) -> Finding:
    h.use("changes_over_time", category="building", area=_here(m))
    return h.finding(m)


def _writer(m: Mission, h: Hands) -> Draft:
    if not m.runs:
        raise AtlasError("no_findings", "None of the specialists could finish a calculation", 422)
    title = m.goal.goal.strip()[:180]
    report = Report(workspace_id=m.ws.id, kind="custom", title=title, locale=m.lang, params={"run_ids": [str(r.id) for r in m.runs]}, created_by=m.job.created_by, job_id=m.job.id)
    m.db.add(report)
    m.db.flush()
    reports.build(m.db, m.ws, report)
    return Draft(report_id=str(report.id), title=title, statements=len(report.content["summary"]))


def _qa(m: Mission, h: Hands) -> Verdict:
    report = m.db.get(Report, uuid.UUID(m.done["report_writer"].report_id))
    results = [texts.localize(r.result, m.lang) for r in m.runs]
    ids = {str(r.id) for r in m.runs}
    summary = report.content["summary"]
    stray = [n for s in summary for n in unverified_numbers(s["text"], [results, [r.sources for r in m.runs]])]
    unsupported = [s["text"] for s in summary if s["run_id"] not in ids]
    unmarked = [s["text"] for s in summary for r in m.runs if str(r.id) == s["run_id"] and r.scenario_version_id and s["kind"] not in ("hypothetical", "assumption")]
    no_source = [r.kind for r in m.runs if not r.sources]
    undated = sorted({s["name"] for r in m.runs for s in r.sources if not s["observed_on"]})
    checks = [
        Check(name="numbers_match_results", passed=not stray, detail=", ".join(stray[:10])),
        Check(name="statements_have_a_calculation", passed=not unsupported, detail="; ".join(unsupported[:3])),
        Check(name="calculations_have_sources", passed=not no_source, detail=", ".join(no_source)),
        Check(name="scenario_results_are_marked", passed=not unmarked, detail="; ".join(unmarked[:3])),
        Check(name="limitations_are_stated", passed=bool(report.content["limitations"]), detail=str(len(report.content["limitations"]))),
        Check(name="sources_are_dated", passed=not undated, detail=", ".join(undated[:10])),
    ]
    return Verdict(passed=all(c.passed for c in checks), checks=checks)


AGENTS = {a.key: a for a in (
    Agent("orchestrator", ("Orchestrator", "Координатор"), ("Reads the goal and chooses the specialists", "Читает задачу и выбирает специалистов"), Plan, frozenset(), _orchestrator, 0),
    Agent("geo_data", ("Geo data", "Геоданные"), ("Lists the data that can be used", "Составляет перечень доступных данных"), Inventory, frozenset({"list_datasets", "list_areas"}), _geo_data),
    Agent("data_quality", ("Data quality", "Качество данных"), ("Checks dates, licences, geometry and duplicates", "Проверяет даты, лицензии, геометрию и повторы"), Quality, frozenset({"data_quality"}), _data_quality),
    Agent("urban_planning", ("Urban planning", "Градостроительство"), ("Building density and land use", "Плотность застройки и использование земли"), Finding, frozenset({"analyse_area", "distribution", "compare_areas"}), _urban),
    Agent("mobility", ("Mobility", "Мобильность"), ("Pedestrian network and walking access", "Пешеходная сеть и доступность пешком"), Finding, frozenset({"analyse_area", "service_coverage"}), _mobility),
    Agent("environmental", ("Environment", "Экология"), ("Green space and access to parks", "Зелень и доступность парков"), Finding, frozenset({"analyse_area", "service_coverage"}), _environment),
    Agent("scenario", ("Scenario", "Сценарии"), ("Compares a scenario with the current state", "Сравнивает сценарий с текущим состоянием"), Finding, frozenset({"compare_scenario"}), _scenario),
    Agent("historical", ("History", "История"), ("Measures change between dated versions", "Измеряет изменения между датированными версиями"), Finding, frozenset({"changes_over_time"}), _historical),
    Agent("report_writer", ("Report writer", "Составитель отчёта"), ("Builds a report from finished calculations", "Собирает отчёт из готовых расчётов"), Draft, frozenset(), _writer, 0),
    Agent("quality_assurance", ("Quality assurance", "Проверка"), ("Checks every number and source in the report", "Сверяет каждое число и источник в отчёте"), Verdict, frozenset(), _qa, 0),
)}


def _run(m: Mission, key: str, position: int) -> BaseModel | None:
    agent, started = AGENTS[key], time.perf_counter()
    hands = Hands(agent, m)
    record = AgentExecution(workspace_id=m.ws.id, job_id=m.job.id, agent=key, prompt_version=f"rules-{agent.version}", status="running", position=position, input=m.goal.model_dump())
    m.db.add(record)
    m.db.flush()
    try:
        out = agent.output.model_validate(agent.run(m, hands).model_dump())
        record.status, record.output = "succeeded", out.model_dump(mode="json")
        if isinstance(out, Finding) and not out.run_ids:
            record.status, record.error = "failed", "; ".join(f["message"] for f in out.not_done)[:1000]
        m.done[key] = out
        return out
    except AtlasError as e:
        record.status, record.error = "failed", e.message
        return None
    except ValidationError:
        record.status, record.error = "failed", "The output of the agent does not match its schema"
        return None
    finally:
        record.duration_ms = int((time.perf_counter() - started) * 1000)
        log_calls(m.db, record, hands.ctx.calls)


def run_mission(db: Session, ws: Workspace, job: Job, progress: Callable[[str, int], None]) -> dict:
    p = job.payload
    m = Mission(db, ws, job, Goal(goal=p["goal"], minutes=p.get("minutes") or 10), p.get("locale", "en"), p.get("area"), uuid.UUID(p["scenario_version_id"]) if p.get("scenario_version_id") else None, {}, [])
    progress("orchestrator", 5)
    plan = _run(m, "orchestrator", 0)
    order = ["geo_data", "data_quality", *plan.specialists, "report_writer", "quality_assurance"]
    for i, key in enumerate(order, 1):
        progress(key, 5 + 90 * i // (len(order) + 1))
        if key == "quality_assurance" and "report_writer" not in m.done:
            continue
        if _run(m, key, i) is None and key in ("geo_data", "report_writer"):
            break
    draft, verdict = m.done.get("report_writer"), m.done.get("quality_assurance")
    return {"specialists": plan.specialists, "report_id": draft.report_id if draft else None, "passed": bool(verdict and verdict.passed), "runs": [str(r.id) for r in m.runs]}
