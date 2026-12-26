"""The data quality report. It keeps what the checks found as codes and counts; the words are put in when the report is shown, as everywhere in ATLAS."""
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import quality, texts
from ..errors import AtlasError
from ..models import Dataset, DatasetVersion, QualityReport, Report, Workspace

AT_ONCE = 20_000  # objects that are checked within a web request, about a second
WORDS = {
    "title": ("Checks of the datasets", "Проверка наборов данных"), "question": ("Can the calculations rely on this data", "Можно ли опираться на эти данные в расчётах"),
    "method": ("Every dataset in use is checked by the same {n} rules: shapes, position, repeats, identifiers, names, source. An error means that an object cannot be used, a warning that it is worth looking at. Remarks for information are not counted against an object.",
               "Каждый используемый набор проверяется по одним и тем же правилам, всего их {n}: контуры, положение, повторы, номера, названия, источник. Ошибка значит, что объект нельзя использовать, предупреждение, что его стоит посмотреть. Пометки «к сведению» объекту не в минус."),
    "datasets": ("Datasets checked", "Проверено наборов"), "objects": ("Objects", "Объектов"), "clean": ("Objects without remarks", "Объектов без замечаний"), "errors": ("Errors", "Ошибки"), "warnings": ("Warnings", "Предупреждения"),
    "by_dataset": ("Datasets", "Наборы данных"), "found": ("What was found", "Что найдено"), "remark": ("Remark", "Замечание"), "level": ("Level", "Уровень"), "count": ("Number", "Количество"), "dataset": ("Dataset", "Набор данных"),
    "error": ("error", "ошибка"), "warning": ("warning", "предупреждение"), "info": ("for information", "к сведению"),
    "said": ("{objects} objects in {datasets} datasets were checked, {share} of them have no errors or warnings.", "Проверено объектов: {objects}, наборов: {datasets}. Без ошибок и предупреждений {share}."),
    "said_errors": ("Errors found: {n}. Datasets with errors: {names}.", "Найдено ошибок: {n}. Наборы с ошибками: {names}."), "said_none": ("No errors were found.", "Ошибок не найдено."),
    "said_most": ("Most often: {what} ({n}), dataset “{name}”.", "Чаще всего: {what} ({n}), набор «{name}»."),
    "said_date": ("The date is not stated for: {names}.", "Не указана дата данных: {names}."), "said_license": ("The licence is not stated for: {names}.", "Не указана лицензия: {names}."),
    "limit_formal": ("The checks find formal mistakes. They do not compare the data with the real city, so an object that is missing or out of date is not found.", "Проверка находит формальные ошибки. Она не сравнивает данные с настоящим городом и не заметит, что объекта не хватает или он устарел."),
    "limit_active": ("Only the versions in use are checked, earlier versions are not.", "Проверены только используемые версии, прежние не проверялись."),
}


def _say(key: str, lang: str, **values) -> str:
    return WORDS[key][lang == "ru"].format(**values)


def current(db: Session, ws: Workspace, user_id: uuid.UUID | None, on_progress=lambda step, pct: None, wait: bool = True) -> list[dict]:
    """The checks of all versions in use. A version that has not been checked yet is checked now. Without `wait` that is done
    only for as many objects as a person can wait for; larger datasets are handed to the worker and left out."""
    room = AT_ONCE
    found = db.execute(select(Dataset, DatasetVersion).join(DatasetVersion, DatasetVersion.id == Dataset.active_version_id).where(Dataset.workspace_id == ws.id).order_by(Dataset.name)).all()
    rows = []
    for i, (d, v) in enumerate(found):
        on_progress("data_quality", 5 + 85 * i // len(found))
        q = db.scalar(select(QualityReport).where(QualityReport.version_id == v.id, QualityReport.status == "succeeded", QualityReport.rules == quality.RULES).order_by(QualityReport.created_at.desc()).limit(1))
        # What is known about the source can be edited without a new version, so an earlier check may be behind.
        if q is None or d.updated_at > q.created_at:
            room -= v.feature_count
            if not wait and room < 0:
                if not db.scalar(select(QualityReport.id).where(QualityReport.dataset_id == d.id, QualityReport.status.in_(("queued", "running"))).limit(1)):
                    quality.request(db, ws, d, user_id)
                continue
            q = QualityReport(workspace_id=ws.id, dataset_id=d.id, version_id=v.id, version_number=v.number, created_by=user_id)
            db.add(q)
            db.flush()
            quality.check(db, ws, q)
        rows.append({"dataset_id": str(d.id), "version_id": str(v.id), "name": d.name, "version": v.number, "observed_on": v.observed_on.isoformat() if v.observed_on else None, "provider": d.provider, "license": d.license, "url": d.source_url,
                     "attribution": d.attribution, "synthetic": d.is_synthetic, "features_used": q.objects, "clean": q.clean, "errors": q.errors, "warnings": q.warnings,
                     "issues": [{k: x[k] for k in ("code", "severity", "count")} for x in q.summary["issues"]]})
    return rows


def build(db: Session, ws: Workspace, report: Report, on_progress=lambda step, pct: None) -> dict:
    rows = current(db, ws, report.created_by, on_progress)
    if not rows:
        raise AtlasError("no_data", "There is no data in this workspace", 422)
    return {"datasets": rows, "area_m2": db.scalar(select(func.ST_Area(func.ST_Transform(Workspace.extent, ws.metric_srid))).where(Workspace.id == ws.id))}


def _remarks(rows: list[dict]) -> list[tuple[dict, dict]]:
    order = {"error": 0, "warning": 1, "info": 2}
    return sorted(((x, r) for r in rows for x in r["issues"]), key=lambda p: (order[p[0]["severity"]], -p[0]["count"], p[1]["name"]))


def summary(rows: list[dict], lang: str) -> list[str]:
    objects, clean = sum(r["features_used"] for r in rows), sum(r["clean"] for r in rows)
    out = [_say("said", lang, objects=texts.number(objects, lang), datasets=len(rows), share=texts.quantity(100 * clean / objects if objects else None, "pct", lang))]
    errors = sum(r["errors"] for r in rows)
    out.append(_say("said_errors", lang, n=texts.number(errors, lang), names=", ".join(r["name"] for r in rows if r["errors"])) if errors else _say("said_none", lang))
    own = [(x, r) for x, r in _remarks(rows) if x["severity"] != "info" and quality.GROUPS[x["code"]][0] != "source"]
    if own:
        x, r = max(own, key=lambda p: p[0]["count"])
        title = texts.quality(x["code"], lang)["title"]
        out.append(_say("said_most", lang, what=title[0].lower() + title[1:], n=texts.number(x["count"], lang), name=r["name"]))
    for key, code in (("said_date", "no_date"), ("said_license", "no_license")):
        if names := [r["name"] for r in rows if any(x["code"] == code for x in r["issues"])]:
            out.append(_say(key, lang, names=", ".join(names)))
    return out


def limitations(lang: str) -> list[str]:
    return [_say("limit_formal", lang), _say("limit_active", lang)]


def section(rows: list[dict], lang: str) -> dict:
    n = lambda v: texts.number(v, lang)  # noqa: E731
    share = lambda r: 100 * r["clean"] / r["features_used"] if r["features_used"] else None  # noqa: E731
    w = lambda key: WORDS[key][lang == "ru"]  # noqa: E731
    objects, clean = sum(r["features_used"] for r in rows), sum(r["clean"] for r in rows)
    metrics = [("datasets", n(len(rows))), ("objects", n(objects)), ("clean", texts.quantity(100 * clean / objects if objects else None, "pct", lang)), ("errors", n(sum(r["errors"] for r in rows))), ("warnings", n(sum(r["warnings"] for r in rows)))]
    column = lambda key, number=True: {"label": w(key), "number": number}  # noqa: E731
    return {
        "title": w("title"), "question": w("question"), "method": _say("method", lang, n=len(quality.GROUPS)), "method_version": quality.RULES, "run_id": None, "map": None, "assumptions": [], "completeness": [],
        "metrics": [{"label": w(k), "value": v, "kind": ""} for k, v in metrics],
        "charts": [{"title": w("clean"), "rows": [{"label": r["name"], "text": texts.quantity(share(r), "pct", lang), "share": round(share(r) or 0, 2)} for r in sorted(rows, key=lambda r: share(r) or 0)[:20]]}],
        "tables": [
            {"title": w("by_dataset"), "columns": [column("dataset", False), column("objects"), column("clean"), column("errors"), column("warnings")],
             "rows": [[r["name"], n(r["features_used"]), texts.quantity(share(r), "pct", lang), n(r["errors"]), n(r["warnings"])] for r in rows]},
            {"title": w("found"), "columns": [column("remark", False), column("dataset", False), column("level", False), column("count")],
             "rows": [[texts.quality(x["code"], lang)["title"], r["name"], w(x["severity"]), n(x["count"])] for x, r in _remarks(rows)]},
        ],
    }


def table(rows: list[dict], lang: str) -> list[list]:
    """Rows of the CSV file."""
    out = [["dataset", "version", "date", "provider", "license", "objects", "without_remarks", "rule", "severity", "meaning", "count"]]
    for r in rows:
        head = [r["name"], r["version"], r["observed_on"] or "", r["provider"] or "", r["license"] or "", r["features_used"], r["clean"]]
        out += [[*head, x["code"], x["severity"], texts.quality(x["code"], lang)["title"], x["count"]] for x in r["issues"]] or [[*head, "", "", "", 0]]
    return out
