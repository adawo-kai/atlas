"""Sentences built from stored results. Every number in them is read from the run, none is typed or generated.

Used by the copilot without a language model, by reports, and as the safe fallback when a model's text fails the number check.
"""
from ..models import AnalysisRun
from ..texts import category, landuse, metric, number, quantity


def _day(iso: str | None) -> str:
    """2020-12-25 as Russian readers write it. The number check reads both forms."""
    y, m, d = (iso or "").split("-") if iso and iso.count("-") == 2 else ("", "", "")
    return f"{d}.{m}.{y}" if y else str(iso)


TOWARDS = {
    "park": ("a park", "парка"), "general_school": ("a school", "школы"), "kindergarten": ("a kindergarten", "детского сада"), "clinic": ("a clinic or hospital", "поликлиники или больницы"), "family_doctor": ("a family doctor", "семейного врача"),
    "pharmacy": ("a pharmacy", "аптеки"), "school": ("a school or kindergarten", "школы или садика"), "healthcare": ("healthcare or a pharmacy", "больницы или аптеки"), "transit_stop": ("a stop", "остановки"),
    "public_facility": ("a public facility", "общественного учреждения"), "public_space": ("a playground or square", "площадки"),
}
NEW = {"park": ("New parks", "Новые парки"), "general_school": ("New schools", "Новые школы"), "kindergarten": ("New kindergartens", "Новые детские сады"), "clinic": ("New clinics", "Новые поликлиники"),
       "family_doctor": ("New family doctors", "Новые семейные врачи"), "school": ("New schools", "Новые школы"), "healthcare": ("New clinics", "Новые поликлиники")}


def claims(run: AnalysisRun, lang: str, place: str | None = None) -> list[dict]:
    if run.status != "succeeded" or not run.result:
        return []
    ru = lang == "ru"
    m = {x["key"]: x for x in run.result["metrics"]}
    t = {x["key"]: x["rows"] for x in run.result["tables"]}
    where = place or run.result["area"].get("name") or (
        ("Вся территория" if ru else "The whole area") if (run.params.get("area") or {}).get("type", "workspace") == "workspace" else ("Выбранная территория" if ru else "The selected area"))
    out: list[dict] = []

    def q(key, signed=False):
        return quantity(m[key]["value"], m[key]["unit"], lang, signed) if key in m else "—"

    def add(en: str, russian: str, *keys: str, kind: str = "calculated"):
        if all(k in m and m[k]["value"] is not None for k in keys):
            out.append({"text": russian if ru else en, "kind": "hypothetical" if run.scenario_version_id and kind == "calculated" else kind, "metrics": list(keys), "run_id": str(run.id)})

    def cat(key="category"):
        return category(run.params.get(key), lang).lower()

    k = run.kind
    if k in ("building_density", "district_overview"):
        add(f"{where}: {q('building_count')} buildings, {q('building_coverage')} of the ground is built over.",
            f"{where}: зданий {q('building_count')}, застроено {q('building_coverage')} земли.", "building_count", "building_coverage")
    if k == "building_density":
        per_ha = number(m["buildings_per_ha"]["value"], lang, 2)
        add(f"The median building covers {q('building_median_footprint')}; the density is {per_ha} buildings per hectare.",
            f"Медианное здание занимает {q('building_median_footprint')}, плотность {per_ha} зданий на гектар.", "building_median_footprint", "buildings_per_ha")
    if k in ("green_space", "district_overview"):
        add(f"Mapped green areas take {q('green_area')}, or {q('green_share')} of the area, including {q('park_count')} parks.",
            f"Отмеченная на карте зелень занимает {q('green_area')}, это {q('green_share')} территории, парков {q('park_count')}.", "green_area", "green_share", "park_count")
    if k == "land_use":
        add(f"Land use is mapped for {q('classified_share')} of the area.", f"Использование земли указано для {q('classified_share')} территории.", "classified_share")
        top = [f"{landuse(r[0], lang).lower()} {quantity(r[3], 'pct', lang)}" for r in t.get("land_use", [])[:3]]
        if top:
            add(f"The largest kinds are {', '.join(top)}.", f"Крупнейшие виды: {', '.join(top)}.", "classified_share")
    if k == "spatial_distribution":
        add(f"{q('object_count')} objects in the category “{cat()}”; the densest tenth of the cells holds {q('top_decile_share')} of them, and {q('cells_empty_share')} of the cells have none.",
            f"Объектов в категории «{cat()}»: {q('object_count')}. В самой плотной десятой части ячеек их {q('top_decile_share')}, а в {q('cells_empty_share')} ячеек нет ни одного.",
            "object_count", "top_decile_share", "cells_empty_share")
        add(f"Placement: {q('pattern').lower()} (nearest neighbour index {q('nearest_neighbour_index')}).",
            f"Характер размещения: {q('pattern').lower()} (индекс ближайшего соседа {q('nearest_neighbour_index')}).", "pattern", "nearest_neighbour_index")
    if k == "facility_coverage":
        unit = "buildings" if "buildings_total" in m else "cells"
        straight = run.params.get("mode") == "straight"
        way = (("in a straight line", "по прямой") if straight else ("on foot along streets", "пешком по улицам"))
        to = TOWARDS.get(run.params.get("category"), ("this service", "этой услуги"))
        add(f"About {q('people_uncovered')} residents have more than {q('threshold_distance')} to walk to {to[0]}; {q('people_coverage_share')} live closer.",
            f"Жителей, которым до {to[1]} дальше {q('threshold_distance')} {way[1]}: примерно {q('people_uncovered')}. Ближе живут {q('people_coverage_share')}.", "people_uncovered", "people_coverage_share")
        add(f"{q('coverage_share')} of {unit} ({q(unit + '_covered')} of {q(unit + '_total')}) are within {q('threshold_distance')} {way[0]} of the nearest object in the category “{cat()}”.",
            f"До категории «{cat()}» не дальше {q('threshold_distance')} {way[1]}: {q('coverage_share')} {'зданий' if unit == 'buildings' else 'ячеек'} ({q(unit + '_covered')} из {q(unit + '_total')}).",
            "coverage_share", f"{unit}_covered", f"{unit}_total")
        add(f"{q(unit + '_uncovered')} {unit} are out of reach.",
            f"Вне доступности {q(unit + '_uncovered')} {'зданий' if unit == 'buildings' else 'ячеек'}.", f"{unit}_uncovered")
        if by := t.get("coverage_by_district"):
            listed = "; ".join(f"{r[0]} {quantity(r[3], 'pct', lang)}" for r in by[:8])
            add(f"Share within reach by district, lowest first: {listed}.", f"Доля в доступности по районам, от худшего: {listed}.", "coverage_share")
    if k in ("accessibility", "district_overview") and "access_by_category" in t:
        rows = [r for r in t["access_by_category"] if r[2] is not None]
        if "people_access_all_share" in m:
            add(f"{q('people_access_all_share')} of about {q('people_total')} residents reach every kind of service checked within {q('threshold_time')} on foot.",
                f"За {q('threshold_time')} пешком все проверенные виды услуг доступны {q('people_access_all_share')} жителей (всего их примерно {q('people_total')}).", "people_access_all_share", "people_total", "threshold_time")
            low = max(rows, key=lambda r: r[6])
            add(f"The weakest link is “{category(low[0], lang).lower()}”: about {quantity(low[6], 'count', lang)} residents have none within reach.",
                f"Слабое место: «{category(low[0], lang).lower()}», рядом нет примерно у {quantity(low[6], 'count', lang)} жителей.", "people_total")
            rows = []
        elif "access_all_share" in m:
            add(f"{q('access_all_share')} of buildings reach every kind of service checked within {q('threshold_time')} on foot.",
                f"За {q('threshold_time')} пешком все проверенные виды услуг доступны из {q('access_all_share')} зданий.", "access_all_share", "threshold_time")
        if rows:
            low = min(rows, key=lambda r: r[2])
            add(f"The weakest link is “{category(low[0], lang).lower()}”: {quantity(low[2], 'pct', lang)} of buildings are within reach.",
                f"Слабое место: «{category(low[0], lang).lower()}», в доступности {quantity(low[2], 'pct', lang)} зданий.", "threshold_time")
    if k == "catchment":
        r = t["catchment"][-1]
        add(f"Within {quantity(r[0], 'min', lang)} on foot: {quantity(r[3], 'count', lang)} buildings and {q('facilities_within')} facilities.",
            f"За {quantity(r[0], 'min', lang)} пешком доступны здания: {quantity(r[3], 'count', lang)}, объекты услуг: {q('facilities_within')}.", "facilities_within")
    if k == "route":
        add(f"The walk is {q('network_distance')}, about {q('walking_time')}; in a straight line it is {q('straight_distance')}.",
            f"Путь пешком {q('network_distance')}, примерно {q('walking_time')}; по прямой {q('straight_distance')}.", "network_distance", "walking_time", "straight_distance")
    if k == "network_check":
        add(f"The pedestrian network is {q('network_length')} long, {q('network_connected_share')} of it in one connected part.",
            f"Длина пешеходной сети {q('network_length')}, в одной связной части {q('network_connected_share')}.", "network_length", "network_connected_share")
    if k == "area_comparison":
        out += _areas(run, t["area_comparison"], lang)
    if k == "district_profile":
        out += _districts(run, lang)
    if k == "underserved":
        noun = "buildings" if "buildings_total" in m else "cells"
        need = int(m["missing_at_least"]["value"])
        add(f"{q(f'{noun}_underserved')} {noun} ({q('underserved_share')}) cannot reach at least {need} kinds of services within {q('threshold_time')} on foot.",
            f"{'Зданий' if noun == 'buildings' else 'Ячеек'}, откуда за {q('threshold_time')} пешком недоступны хотя бы {need} вида услуг: {q(f'{noun}_underserved')} ({q('underserved_share')}).", f"{noun}_underserved", "underserved_share", "threshold_time")
        add(f"About {q('people_underserved')} residents live there, {q('people_underserved_share')} of all.",
            f"Там живут примерно {q('people_underserved')} жителей, это {q('people_underserved_share')} всех.", "people_underserved", "people_underserved_share")
        if zones := t.get("underserved_zones"):
            z = zones[0]
            place = f" ({z[1]})" if z[1] else ""
            add(f"The largest of {q('underserved_zones')} zones{place} holds {quantity(z[2], 'count', lang)} {noun}; missing most there: {category(z[4], lang).lower()}.",
                f"Самая большая зона из {q('underserved_zones')}{place}: {quantity(z[2], 'count', lang)} {'зданий' if noun == 'buildings' else 'ячеек'}; чаще всего там не хватает: {category(z[4], lang).lower()}.", "underserved_zones")
    if k == "school_load":
        add(f"{q('schools_over')} of {q('schools_known')} schools with known numbers have more pupils than places: {q('school_load')} pupils for every 100 places on average.",
            f"Учеников больше, чем мест, в школах: {q('schools_over')} из {q('schools_known')}, где числа известны. В среднем на 100 мест приходится {q('school_load')} учеников.", "schools_over", "schools_known", "school_load")
        add(f"The full schools lack {q('places_lacking')} places.", f"Переполненным школам не хватает мест: {q('places_lacking')}.", "places_lacking")
    if k == "site_search":
        who = next(x for x in ("people", "buildings", "cells") if f"sites_{x}_gain" in m)
        noun = {"people": ("residents", "жителей"), "buildings": ("buildings", "зданий"), "cells": ("cells", "ячеек")}[who]
        if t.get("sites"):
            new = NEW[run.params["category"]]
            add(f"{new[0]} in the {q('sites_found')} places found would be within {q('threshold_time')} on foot for {q(f'sites_{who}_gain')} {noun[0]} who have none now: {q('sites_share_before')} today, {q('sites_share_after')} with them.",
                f"{new[1]} в найденных местах ({q('sites_found')}): {noun[1]}, у которых они появятся не дальше {q('threshold_time')} пешком, {q(f'sites_{who}_gain')}. Доля вырастет с {q('sites_share_before')} до {q('sites_share_after')}.",
                "sites_found", f"sites_{who}_gain", "sites_share_before", "sites_share_after", kind="hypothetical")
            z = t["sites"][0]
            place = f" ({z[1]})" if z[1] else ""
            add(f"The best place{place} helps {quantity(z[2], 'count', lang)} {noun[0]} and has {quantity(z[3], 'm2', lang)} of free land.",
                f"Самое полезное место{place}: {noun[1]}, которым оно поможет, {quantity(z[2], 'count', lang)}, свободной земли {quantity(z[3], 'm2', lang)}.", "sites_found", kind="hypothetical")
        else:
            add("No free place was found that would help anybody.", "Свободного места, которое кому-то поможет, не нашлось.", "sites_found")
    if k == "transit_reach":
        who = "people" if "people_on_foot" in m else "buildings"
        noun = {"people": ("residents", "жителей"), "buildings": ("buildings", "зданий")}[who]
        add(f"Within {q('threshold_time')}: {q(f'{who}_on_foot')} {noun[0]} on foot and {q(f'{who}_by_transit')} with public transport.",
            f"За {q('threshold_time')} доступно {noun[1]}: пешком {q(f'{who}_on_foot')}, с транспортом {q(f'{who}_by_transit')}.", f"{who}_on_foot", f"{who}_by_transit", "threshold_time")
    if k == "detour":
        noun = "buildings" if "buildings_total" in m else "cells"
        add(f"In a straight line {q('coverage_straight')} of {noun} are within reach of {cat()}, along streets only {q('coverage_network')}.",
            f"{cat().capitalize()}: по прямой в доступности {q('coverage_straight')} {'зданий' if noun == 'buildings' else 'ячеек'}, по улицам {q('coverage_network')}.", "coverage_straight", "coverage_network")
        if "detour_median" in m:
            r = number(m["detour_median"]["value"], lang, 2)
            add(f"The walk is typically {r} times as long as the straight line.", f"Путь пешком обычно длиннее прямой в {r} раза.", "detour_median")
    if k in ("scenario_comparison", "plans_comparison"):
        rows = [r for r in t[k] if r[3]]
        for r in sorted(rows, key=lambda r: -abs(r[4] or r[3]))[:6]:
            unit = r[0]["unit"]
            name = metric(r[0]["key"], lang, r[0].get("params"))
            diff = quantity(r[3], "pp" if unit == "pct" else unit, lang, True)
            if not any(d in diff for d in "123456789"):
                continue  # a change too small to be read in the units of the text; the table still has it
            out.append({"text": f"{name}: {quantity(r[1], unit, lang)} → {quantity(r[2], unit, lang)} ({diff}).", "kind": "hypothetical", "metrics": [r[0]["key"]], "run_id": str(run.id)})
        add(f"{q('metrics_unchanged')} indicators stay the same.", f"Без изменений остались показатели: {q('metrics_unchanged')}.", "metrics_unchanged", kind="hypothetical")
        if not rows:
            out.insert(0, {"text": ("Сценарий не изменил ни один из показателей." if ru else "The scenario changes none of the indicators.") if k == "scenario_comparison" else
                           ("По этим показателям сценарии не отличаются." if ru else "The two scenarios do not differ in these indicators."), "kind": "hypothetical", "metrics": ["metrics_changed"], "run_id": str(run.id)})
    if k == "temporal_change":
        v = t["versions"]
        add(f"Between {v[0][1]} and {v[1][1]}: {q('objects_added')} outlines added, {q('objects_removed')} removed, {q('objects_reshaped')} reshaped, {q('objects_same')} unchanged.",
            f"Между {_day(v[0][1])} и {_day(v[1][1])}: добавлено {q('objects_added')}, удалено {q('objects_removed')}, изменён контур у {q('objects_reshaped')}, без изменений {q('objects_same')}.",
            "objects_added", "objects_removed", "objects_reshaped", "objects_same")
        add(f"The mapped area went from {q('mapped_area_before')} to {q('mapped_area_after')}.", f"Площадь на карте: была {q('mapped_area_before')}, стала {q('mapped_area_after')}.",
            "mapped_area_before", "mapped_area_after")
    return out


def _districts(run: AnalysisRun, lang: str) -> list[dict]:
    table = next(t for t in run.result["tables"] if t["key"] == "district_profile")
    at = {c["key"]: i for i, c in enumerate(table["columns"])}
    out = []
    for key in ("building_coverage", "green_share", "access_all_share"):
        rows = sorted((r for r in table["rows"] if key in at and r[at[key]] is not None), key=lambda r: r[at[key]])
        if len(rows) < 2:
            continue
        low, high = ((r[0], quantity(r[at[key]], "pct", lang)) for r in (rows[0], rows[-1]))
        by_people = key == "access_all_share" and any(a["code"] == "shares_of_people" for a in run.result["assumptions"])
        name = metric("people_access_all_share" if by_people else key, lang)
        text = f"{name}: больше всего {high[1]} ({high[0]}), меньше всего {low[1]} ({low[0]})." if lang == "ru" else f"{name}: highest {high[1]} ({high[0]}), lowest {low[1]} ({low[0]})."
        out.append({"text": text, "kind": "hypothetical" if run.scenario_version_id else "calculated", "metrics": [f"district_{key}_max", f"district_{key}_min"], "run_id": str(run.id)})
    return out


def _areas(run: AnalysisRun, rows: list, lang: str) -> list[dict]:
    names = [c["key"] for c in next(t for t in run.result["tables"] if t["key"] == "area_comparison")["columns"]][1:]
    out = []
    for key in ("building_coverage", "green_share", "access_all_share", "access:park"):
        row = next((r for r in rows if r[0]["key"] == key), None)
        if not row or any(v is None for v in row[1:]):
            continue
        ranked = sorted(zip(names, row[1:], strict=True), key=lambda x: -x[1])
        text = ", ".join(f"{n} {quantity(v, row[0]['unit'], lang)}" for n, v in ranked)
        out.append({"text": f"{metric(key, lang).replace(': ', ' ')}: {text}.", "kind": "calculated", "metrics": [key], "run_id": str(run.id)})
    return out
