"""Report exports: HTML, PDF, CSV, GeoJSON. All four are made from the same view of the stored runs."""
import csv
import io
import json
import re
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy.orm import Session

from .. import texts
from ..models import AnalysisRun, Report, Workspace
from . import build, dataquality, svgmap

HERE = Path(__file__).parent
_env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=select_autoescape(["html"]), trim_blocks=True, lstrip_blocks=True)
WORDS = {
    "summary": ("Summary", "Главное"), "area": ("Area", "Территория"), "generated": ("Generated", "Создан"), "sources": ("Data sources", "Источники данных"), "method": ("Method", "Метод"),
    "limitations": ("Limitations", "Ограничения"), "assumptions": ("Assumptions", "Допущения"), "scenario": ("Scenario", "Сценарий"), "indicator": ("Indicator", "Показатель"), "value": ("Value", "Значение"),
    "provider": ("Provider", "Поставщик"), "date": ("Date of data", "Дата данных"), "license": ("Licence", "Лицензия"), "objects": ("Objects used", "Использовано объектов"), "dataset": ("Dataset", "Набор данных"),
    "whole": ("Whole area", "Вся территория"), "drawn": ("Drawn area", "Нарисованная территория"), "completeness": ("Data completeness", "Полнота данных"), "synthetic": ("synthetic demonstration data", "синтетические демонстрационные данные"),
    "hypothetical": ("Modeled result under the selected assumptions. It is not a forecast.", "Модельный результат при выбранных допущениях. Это не прогноз."),
    "skipped": ("Not included", "Не вошло"), "no_date": ("not stated", "не указана"), "made_with": ("Made with ATLAS from the data listed above. A planning aid, not an engineering certificate.", "Сделано в ATLAS по данным, перечисленным выше. Помощь в планировании, а не инженерное заключение."),
    "version": ("version", "версия"), "observed": ("observed", "из данных"), "estimated": ("estimate", "оценка"), "assumption": ("assumption", "допущение"),
}


def cell_text(v, unit: str, lang: str, row_unit: str | None = None, signed: bool = False) -> str:
    if v is None:
        return "—"
    if isinstance(v, dict):
        return v["label"]
    if unit in ("text", "date"):
        return str(v)
    if unit == "value":
        unit = row_unit or "decimal"
    return texts.quantity(v, unit, lang, signed)


# Shares worth seeing as bars: table and its columns. Tables whose rows are indicators are drawn by indicator instead.
BARS = {"access_by_category": ("coverage_share",), "land_use": ("share",), "coverage_by_district": ("coverage_share", "people_share"), "missing_by_category": ("lacking_share",), "district_profile": ("building_coverage", "green_share", "access_all_share"), "sites": ()}
SIDE_BY_SIDE = ("scenario_comparison", "plans_comparison", "area_comparison")
MOST_BARS, MOST_CHARTS = 20, 4


def _chart(title: str, rows: list[tuple[str, float]], lang: str) -> dict | None:
    """Bars from zero. The longest is the full width and every bar has its figure beside it."""
    top = max((v for _, v in rows), default=0)
    if top <= 0 or len(rows) < 2:
        return None
    return {"title": title, "rows": [{"label": n, "text": texts.quantity(v, "pct", lang), "share": round(100 * v / top, 2)} for n, v in rows]}


def charts(t: dict, lang: str) -> list[dict]:
    name = lambda v: v["label"] if isinstance(v, dict) else str(v)  # noqa: E731
    out = []
    if t["key"] in BARS:
        for i, c in enumerate(t["columns"]):
            if c["key"] in BARS[t["key"]]:
                rows = [(name(r[0]), r[i]) for r in t["rows"] if r[i] is not None and r[0] is not None]
                out.append(_chart(c["label"] if len(BARS[t["key"]]) > 1 else t["title"], sorted(rows, key=lambda x: -x[1])[:MOST_BARS], lang))
    elif t["key"] in SIDE_BY_SIDE:
        sides = [i for i, c in enumerate(t["columns"]) if i and c["key"] not in ("difference", "change_pct")]
        difference = next((i for i, c in enumerate(t["columns"]) if c["key"] == "difference"), None)
        for r in t["rows"]:
            # A comparison shows the indicators that a person would see change.
            if r[0].get("unit") == "pct" and (difference is None or abs(r[difference] or 0) >= 0.05):
                out.append(_chart(r[0]["label"], [(t["columns"][i]["label"], r[i]) for i in sides if r[i] is not None], lang))
    return [x for x in out if x][:MOST_CHARTS]


def view(db: Session, ws: Workspace, report: Report) -> dict:
    lang = report.locale
    c = report.content
    w = {k: v[lang == "ru"] for k, v in WORDS.items()}
    sections, drawn_before = [], {}
    for run in build.load_runs(db, report):
        shown = texts.localize(run.result, lang)
        drawn = svgmap.render(db, ws, run, lang, memo=drawn_before)
        tables = []
        for t in shown["tables"]:
            rows = []
            for r in t["rows"]:
                row_unit = r[0]["unit"] if isinstance(r[0], dict) and "unit" in r[0] else None
                rows.append([cell_text(v, col["unit"], lang, ("pp" if row_unit == "pct" else row_unit) if col["key"] == "difference" else row_unit,
                                       col["key"] in ("difference", "change_pct")) for v, col in zip(r, t["columns"], strict=True)])
            tables.append({"title": t["title"], "columns": [{"label": x["label"], "number": x["unit"] not in ("text", "category", "landuse", "metric", "op", "date")} for x in t["columns"]], "rows": rows})
        sections.append({
            "title": texts.analysis(run.kind, lang)["title"] + (f": {texts.category(run.params['category'], lang).lower()}" if run.params.get("category") else ""), "question": texts.analysis(run.kind, lang)["question"], "method": texts.analysis(run.kind, lang)["method"], "method_version": run.method_version,
            "metrics": [{"label": m["label"], "value": texts.quantity(m["value"], m["unit"], lang), "kind": w.get(m["kind"], "")} for m in shown["metrics"]],
            "charts": [x for t in shown["tables"] for x in charts(t, lang)], "tables": tables, "map": json.loads(drawn) if drawn else None, "assumptions": [a["text"].rstrip(".") for a in shown["assumptions"]],
            "completeness": [f"{x['label']}: {texts.quantity(x['share'] * 100, 'pct', lang)}" for x in shown["completeness"]], "run_id": str(run.id),
        })
    if "quality" in c:
        sections.append(dataquality.section(c["quality"], lang))
    area_type = (report.params.get("area") or {}).get("type", "workspace")
    when = datetime.fromisoformat(c["generated_at"])
    return {
        "lang": lang, "w": w, "title": report.title, "workspace": c["workspace"], "area": c["area"] or (w["whole"] if area_type == "workspace" else w["drawn"]),
        "area_size": texts.quantity(c["area_m2"], "m2", lang), "generated": when.strftime("%d.%m.%Y %H:%M UTC" if lang == "ru" else "%d %B %Y, %H:%M UTC"), "scenario": c["scenario"], "scenario_text": _plans(c["scenario"], w),
        "summary": [s["text"] for s in c["summary"]], "sections": sections, "limitations": c["limitations"],
        "skipped": [f"{texts.analysis(s['kind'], lang)['title']}: {s['message']}" for s in c["skipped"]],
        "sources": [{"name": s["name"], "version": s["version"], "provider": s["provider"] or "—", "date": s["observed_on"] or w["no_date"], "license": s["license"] or w["no_date"],
                     "url": s["url"] if re.match(r"^https?://", s["url"] or "") else None, "attribution": s["attribution"], "objects": texts.number(s["features_used"], lang), "synthetic": s["synthetic"]} for s in c["sources"]],
    }


def _plans(s: dict | None, w: dict) -> str | None:
    return s and "; ".join(f"{x['name']}, {w['version']} {x['version']}" for x in (s, s.get("other")) if x)


def to_html(v: dict) -> str:
    return _env.get_template("report.html").render(**v)


def _narrow(t: dict, most: int = 6) -> list[dict]:
    """A page has room for about seven columns. A wider table is continued below, with the first column repeated."""
    rest = list(range(1, len(t["columns"])))
    if len(rest) <= most:
        return [t]
    pieces = -(-len(rest) // most)
    size = -(-len(rest) // pieces)
    parts = [[0, *rest[i:i + size]] for i in range(0, len(rest), size)]
    return [{"title": t["title"] if n == 0 else None, "columns": [t["columns"][i] for i in part], "rows": [[r[i] for i in part] for r in t["rows"]]} for n, part in enumerate(parts)]


def to_pdf(v: dict) -> bytes:
    """Typst receives the content as JSON data, never as markup, so text from a dataset cannot become document code."""
    import typst
    data = json.loads(json.dumps(v))
    images = {}
    for s in data["sections"]:
        s["tables"] = [part for t in s["tables"] for part in _narrow(t)]
    for i, s in enumerate(data["sections"]):
        if s["map"]:
            images[str(i)] = s["map"].pop("svg")
    return typst.compile((HERE / "templates" / "report.typ").read_bytes(), format="pdf", font_paths=[str(HERE / "fonts")], ignore_system_fonts=True,
                         sys_inputs={"data": json.dumps(data, ensure_ascii=False), "maps": json.dumps(images, ensure_ascii=False)})


def cell(x):
    """Spreadsheets run cells that start with these characters as formulas."""
    return "'" + x if isinstance(x, str) and x[:1] in ("=", "+", "-", "@", "\t", "\r") else x


def to_csv(runs: list[AnalysisRun], lang: str) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["analysis", "table", "row", "column", "value", "unit"])
    for run in runs:
        shown = texts.localize(run.result, lang)
        title = texts.analysis(run.kind, lang)["title"]
        for m in shown["metrics"]:
            w.writerow([cell(x) for x in (title, "", m["label"], "", m["value"], m["unit"])])
        for t in shown["tables"]:
            for i, r in enumerate(t["rows"], 1):
                row_unit = r[0].get("unit") if isinstance(r[0], dict) else None
                name = r[0]["label"] if isinstance(r[0], dict) else r[0]
                for v, col in list(zip(r, t["columns"], strict=True))[1:]:
                    w.writerow([cell(x) for x in (title, t["title"], name if name is not None else i, col["label"], v["label"] if isinstance(v, dict) else v, row_unit if col["unit"] == "value" else col["unit"])])
    return "\ufeff" + out.getvalue()


def quality_csv(rows: list[dict], lang: str) -> str:
    out = io.StringIO()
    csv.writer(out).writerows([cell(x) for x in row] for row in dataquality.table(rows, lang))
    return "\ufeff" + out.getvalue()


def to_geojson(runs: list[AnalysisRun], lang: str) -> dict:
    features = []
    for run in runs:
        if run.geo:
            title = texts.analysis(run.kind, lang)["title"]
            for f in run.geo["features"]:
                features.append({**f, "properties": {**f["properties"], "analysis": title, "run_id": str(run.id), "hypothetical": run.scenario_version_id is not None}})
    return {"type": "FeatureCollection", "features": features}
