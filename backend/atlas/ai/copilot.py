"""Answers a question with evidence. The flow is the same with and without a language model:
understand -> check data -> call approved tools -> validate -> explain -> cite."""
import json
import re
import time
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import texts
from ..config import settings
from ..errors import AtlasError
from ..models import (
    AgentExecution,
    AgentToolCall,
    AIUsage,
    AnalysisRun,
    Conversation,
    Message,
    Workspace,
)
from . import planner, providers, tools
from .narrate import claims


def _t(lang: str, en: str, ru: str) -> str:
    return ru if lang == "ru" else en


def ask(db: Session, ws: Workspace, conversation: Conversation, question: str, lang: str, focus_area: dict | None = None, focus_scenario: uuid.UUID | None = None) -> Message:
    history = [{"role": m.role, "content": m.text} for m in db.scalars(
        select(Message).where(Message.conversation_id == conversation.id).order_by(Message.created_at.desc()).limit(8))][::-1]
    while history and history[0]["role"] != "user":
        history.pop(0)
    db.add(Message(conversation_id=conversation.id, role="user", text=question))
    db.flush()
    ctx = tools.ToolContext(db, ws, lang, conversation.user_id, focus_area, focus_scenario)
    started = time.perf_counter()
    outputs: list[dict] = []

    def run_tool(name: str, arguments: dict):
        ok, out = tools.call(ctx, name, arguments, set(tools.TOOLS), settings().ai_max_tool_calls)
        outputs.append(out)
        return ok, out

    provider = providers.configured()
    completion, problem = None, None
    if provider:
        spec = [{"name": t.name, "description": t.description, "input_schema": t.args.model_json_schema()} for t in tools.TOOLS.values()]
        try:
            completion = provider.answer(question, history, spec, run_tool)
            _record_usage(db, ws, completion)
            stray = unverified_numbers(completion.text, outputs, question)
            if stray:
                # The text is not shown. The checked sentences below take its place.
                problem, completion = "numbers_not_in_results", None
        except AtlasError as e:
            problem = e.code
    if completion:
        text, intent = completion.text, "model"
    else:
        if not ctx.runs:
            text, intent = _local(ctx, question, lang, run_tool)
        else:
            text, intent = " ".join(c["text"] for r in ctx.runs for c in claims(r, lang)), "verified_sentences"

    evidence = {
        "intent": intent, "provider": completion.provider if completion else "local", "model": completion.model if completion else None, "fallback_reason": problem,
        "claims": [_claim(c, ctx.runs, lang) for r in ctx.runs for c in claims(r, lang)], "runs": [_run_card(r, lang) for r in ctx.runs],
        "sources": _sources(ctx, outputs), "tools": [{k: c[k] for k in ("tool", "arguments", "ok", "error_code", "run_id")} for c in ctx.calls],
        "interpretation": bool(completion), "next": _next(ctx, question, lang),
    }
    message = Message(conversation_id=conversation.id, role="assistant", text=text, evidence=evidence)
    db.add(message)
    db.flush()
    execution = AgentExecution(workspace_id=ws.id, message_id=message.id, agent="copilot", prompt_version=providers.PROMPT_VERSION if completion else "rules-1", status="succeeded",
                               input={"question": question[:2000]}, output={"intent": intent, "runs": [str(r.id) for r in ctx.runs]}, error=problem, duration_ms=int((time.perf_counter() - started) * 1000))
    db.add(execution)
    db.flush()
    log_calls(db, execution, ctx.calls)
    return message


def log_calls(db: Session, execution: AgentExecution, calls: list[dict]) -> None:
    for c in calls:
        db.add(AgentToolCall(execution_id=execution.id, tool=c["tool"], arguments=json.loads(json.dumps(c["arguments"], default=str)), ok=c["ok"], error_code=c["error_code"],
                             run_id=uuid.UUID(c["run_id"]) if c["run_id"] else None, duration_ms=c["duration_ms"]))
    db.flush()


def _record_usage(db: Session, ws: Workspace, c: providers.Completion) -> None:
    db.add(AIUsage(org_id=ws.org_id, workspace_id=ws.id, provider=c.provider, model=c.model, input_tokens=c.input_tokens, output_tokens=c.output_tokens))


def _run_card(r: AnalysisRun, lang: str) -> dict:
    shown = texts.localize(r.result, lang)
    return {"id": str(r.id), "kind": r.kind, "title": texts.analysis(r.kind, lang)["title"], "method": texts.analysis(r.kind, lang)["method"], "method_version": r.method_version,
            "area": r.result["area"]["name"], "area_type": (r.params.get("area") or {}).get("type"), "hypothetical": r.scenario_version_id is not None,
            "limitations": [x["text"] for x in shown["limitations"]], "assumptions": [x["text"] for x in shown["assumptions"]],
            "completeness": [{"label": x["label"], "share": x["share"]} for x in shown["completeness"]]}


def _claim(c: dict, runs: list[AnalysisRun], lang: str) -> dict:
    run = next(r for r in runs if str(r.id) == c["run_id"])
    return {**c, "analysis": texts.analysis(run.kind, lang)["title"], "datasets": [s["dataset_id"] for s in run.sources]}


def _sources(ctx: tools.ToolContext, outputs: list[dict]) -> list[dict]:
    found = {s["dataset_id"]: {"dataset_id": s["dataset_id"], "dataset": s["name"], "provider": s["provider"], "date": s["observed_on"], "license": s["license"], "url": s["url"]}
             for r in ctx.runs for s in r.sources}
    for o in outputs:
        for s in o.get("sources", []):
            if "dataset_id" in s:
                found.setdefault(s["dataset_id"], s)
    return list(found.values())


# ——— answers without a model
EXAMPLES = {
    "en": ["Which areas have limited access to parks?", "Compare the districts", "Where should a new park be built?", "Which places lack several services at once?", "What changed in buildings since 2020?", "What does the scenario change?", "Are there errors in the data?", "How is walking access calculated?"],
    "ru": ["Где не хватает парков?", "Сравни районы", "Где построить новый парк?", "Где не хватает сразу нескольких услуг?", "Что изменилось в зданиях с 2020 года?", "Что меняет сценарий?", "Есть ли ошибки в данных?", "Как считается пешая доступность?"],
}
Q = {  # questions that go further, by a short name
    "districts": ("Compare the districts", "Сравни районы"), "several": ("Which places lack several services at once?", "Где не хватает сразу нескольких услуг?"),
    "detour": ("How much longer is the walk than the straight line?", "Насколько путь пешком длиннее, чем по прямой?"), "quality": ("Are there errors in the data?", "Есть ли ошибки в данных?"),
    "parks": ("Which areas have limited access to parks?", "Где не хватает парков?"), "density": ("What is the building density?", "Какая плотность застройки?"), "green": ("How much green space is there?", "Сколько здесь зелени?"),
    "changes": ("What changed in buildings since 2020?", "Что изменилось в зданиях с 2020 года?"), "access": ("How is walking access calculated?", "Как считается пешая доступность?"),
    "new_park": ("Where should a new park be built?", "Где построить новый парк?"), "new_school": ("Where should a new school be built?", "Где построить новую школу?"),
    "two": ("Compare the two scenarios", "Сравни два сценария"), "scenario": ("What does the scenario change?", "Что меняет сценарий?"),
}
NEXT = {  # what a planner would look at after a calculation
    "site_search": ("new_school", "parks", "scenario"), "facility_coverage": ("new_park", "several", "detour"), "accessibility": ("several", "detour", "districts"), "underserved": ("districts", "detour", "parks"), "detour": ("several", "access"),
    "building_density": ("districts", "changes", "green"), "green_space": ("parks", "districts"), "district_overview": ("districts", "several"), "district_profile": ("several", "density"), "area_comparison": ("districts", "several"),
    "scenario_comparison": ("two", "several"), "plans_comparison": ("scenario", "quality"), "temporal_change": ("quality", "density"), "land_use": ("density", "green"), "spatial_distribution": ("density", "several"),
}


def _next(ctx: tools.ToolContext, question: str, lang: str) -> list[str]:
    """Up to three further questions that this program can answer. Nothing is offered twice in a row."""
    keys = NEXT.get(ctx.runs[-1].kind, ()) if ctx.runs else ("density", "several") if any(c["tool"] == "data_quality" for c in ctx.calls) else ()
    return [q for q in (Q[k][lang == "ru"] for k in keys) if q.casefold() != question.strip().casefold()][:3]


SUBJECTS = {"population": "населении", "traffic": "движении транспорта", "prices": "ценах", "air and noise": "качестве воздуха и шуме", "crime": "преступности",
            "weather and climate": "погоде и климате", "income": "доходах"}


def _local(ctx: tools.ToolContext, question: str, lang: str, run_tool) -> tuple[str, str]:
    plan = planner.plan(question, ctx)
    if plan.intent == "unknown":
        return _t(lang, "I did not recognise this question. Without a language model I answer a fixed set of questions about the data of this workspace, for example: ",
                  "Я не распознал вопрос. Без языковой модели я отвечаю на определённый набор вопросов о данных этой области, например: ") + "; ".join(EXAMPLES[lang]) + ".", "unknown"
    ok, out = run_tool(*plan.steps[0])
    if plan.intent == "unavailable":
        names = ", ".join(d["name"] for d in out.get("datasets", [])) or _t(lang, "none", "нет")
        return _t(lang, f"There is no dataset about {plan.subject} in this workspace, so I cannot answer and will not estimate it. Available datasets: {names}.",
                  f"В этой рабочей области нет данных о {SUBJECTS[plan.subject]}, поэтому ответить нельзя, а придумывать я не буду. Доступные наборы: {names}."), "unavailable"
    if not ok:
        return _failure(out, lang), "unavailable"
    if ctx.runs:
        lead = _t(lang, "Modeled result under the selected assumptions. ", "Модельный результат при выбранных допущениях. ") if plan.intent in ("scenario", "plans") else ""
        return lead + " ".join(c["text"] for c in claims(ctx.runs[-1], lang)), plan.intent
    if plan.intent == "quality":
        if not out["datasets"] and not out["being_checked"]:
            return _t(lang, "There is no data yet.", "Данных пока нет."), plan.intent
        waiting = [_t(lang, f"Datasets that are being checked right now: {out['being_checked']}. Ask again in a minute.", f"Сейчас проверяется наборов: {out['being_checked']}. Спросите ещё раз через минуту.")] if out["being_checked"] else []
        return " ".join([*out["ready_sentences"], *waiting, out["limitations"][0]]), plan.intent
    if plan.intent == "datasets":
        lines = [f"{d['name']}: {texts.number(d['objects'], lang)} ({d['date'] or '—'})" for d in out["datasets"]]
        return _t(lang, "Datasets in this workspace: ", "Наборы данных в этой области: ") + ("; ".join(lines) or "—") + ".", plan.intent
    if plan.intent == "find":
        label = texts.category(out["category"], lang)
        where = out["area"] or _t(lang, "the whole workspace", "вся рабочая область")
        text = f"{label}, {where}: {texts.number(out['total'], lang)}."
        if len(out["by_kind"]) > 1:
            text += _t(lang, " By type in the source: ", " По типам источника: ") + ", ".join(f"{k['kind'] or '—'} {texts.number(k['count'], lang)}" for k in out["by_kind"]) + "."
        names = list(dict.fromkeys(o["name"] for o in out["named_examples"]))[:6]
        return text + (_t(lang, " For example: ", " Например: ") + ", ".join(names) + "." if names else ""), plan.intent
    return f"{out['title']}. {out['method']}", plan.intent


def _failure(out: dict, lang: str) -> str:
    code = out["error"]
    fixed = {
        "no_data": ("This cannot be calculated: the area has no data of the required category.", "Посчитать нельзя: на этой территории нет данных нужной категории."),
        "no_network": ("This cannot be calculated: there are no streets or paths in this workspace.", "Посчитать нельзя: в рабочей области нет улиц и дорожек."),
        "no_scenario": ("There is no scenario in this workspace yet. Create one in Scenario Lab.", "В этой области пока нет сценария. Создайте его в лаборатории сценариев."),
        "one_scenario": ("Two scenarios are needed, and there are not that many yet.", "Для сравнения нужны два сценария, а их пока меньше."),
        "no_districts": ("This needs at least two mapped districts with names.", "Для этого нужны хотя бы два района с названиями."),
        "no_history": ("Change cannot be measured: there are no two dated versions of this data.", "Изменения измерить нельзя: нет двух датированных версий этих данных."),
        "no_selection": ("Select an area on the map first.", "Сначала выберите территорию на карте."),
    }
    return fixed[code][lang == "ru"] if code in fixed else out["message"]


# ——— number check for model text
_NUMBER = re.compile(r"\d{1,3}(?:[ \u00a0\u202f,.]\d{3})+(?!\d)(?:[.,]\d+)?|\d+(?:[.,]\d+)?")
_DATE = re.compile(r"\b(?:(\d{4})-(\d\d)-(\d\d)|(\d{1,2})\.(\d{1,2})\.(\d{4}))\b")


def _readings(token: str) -> set[tuple[float, int]]:
    """All readings of a written number with their decimals: '1,234' is 1234 in English and 1.234 in Russian."""
    t = re.sub(r"[ \u00a0\u202f]", "", token)
    head, sep, tail = re.fullmatch(r"(.*?)(?:([.,])(\d+))?", t).groups()
    if not sep:
        return {(float(t), 0)}
    out = set()
    if sep not in head:
        out.add((float(re.sub(r"[.,]", "", head) + "." + tail), len(tail)))
    if re.fullmatch(r"\d{1,3}([.,])\d{3}(\1\d{3})*", t):
        out.add((float(re.sub(r"[.,]", "", t)), 0))
    return out


def _dates(text: str) -> set[str]:
    return {f"{m[1]}-{m[2]}-{m[3]}" if m[1] else f"{m[6]}-{int(m[5]):02d}-{int(m[4]):02d}" for m in _DATE.finditer(text)}


def unverified_numbers(text: str, outputs: list[dict], question: str = "") -> list[str]:
    """Numbers and dates in the text that appear neither in tool results nor in the question. Rounding to what is written is allowed."""
    known, dates = {v for t in _NUMBER.findall(question) for v, _ in _readings(t)}, _dates(question)
    converted: set[float] = set()  # m² as ha and km², m as km

    def collect(x):
        if isinstance(x, bool) or x is None:
            return
        if isinstance(x, int | float):
            known.add(abs(float(x)))
            converted.update({abs(x) / 1e4, abs(x) / 1e6, abs(x) / 1000})
        elif isinstance(x, str):
            dates.update(_dates(x))
            known.update(v for t in _NUMBER.findall(x) for v, _ in _readings(t))
        elif isinstance(x, dict):
            for v in x.values():
                collect(v)
        elif isinstance(x, list | tuple):
            for v in x:
                collect(v)
    collect(outputs)

    def supported(token: str) -> bool:
        for value, decimals in _readings(token):
            tolerance = 0.5 * 10**-decimals + 1e-9
            if any(abs(k - value) <= tolerance for k in known) or any(abs(k - value) <= min(tolerance, 0.05 * k) for k in converted):
                return True
        return False
    stray = sorted(_dates(text) - dates)
    return stray + [t for t in _NUMBER.findall(_DATE.sub(" ", text)) if not supported(t)]
