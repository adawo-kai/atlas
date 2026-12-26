"""Local question understanding: keyword rules in English and Russian that choose a tool. No model, no network, no cost.

It recognises a fixed set of questions and says so when it does not understand, instead of guessing.
"""
import re
from dataclasses import dataclass, field

from sqlalchemy import exists, select

from ..models import Dataset, Feature
from . import tools

CATEGORY_WORDS = [  # first match wins, so the more specific words stand first
    ("transit_stop", r"\b(bus stop|stops?\b|transit|останов(?:к|ок)|автобус)"), ("healthcare", r"(hospital|clinic|pharmac|doctor|health|больниц|клиник|аптек|поликлиник|медицин|врач)"),
    ("school", r"(school|kindergarten|universit|college|educat|школ|детск\w* сад|садик|университет|вуз|образован)"),
    ("public_space", r"(playground|sports? ground|square\b|детск\w* площад|спортивн\w* площад|спортплощад)"),
    ("park", r"(\bparks?\b|\bпарк(?!ов\w* автом|инг))"), ("public_facility", r"(librar|museum|police|post office|theat|public facilit|библиотек|музе|полици|почт|театр|учрежден)"),
    ("building", r"(building|house|здани|дома\b|домов|строени)"), ("green", r"(lawn|garden|\bgreen|зелен|зелён|газон|сквер)"), ("road", r"(street|road|улиц|дорог)"),
    ("water", r"(river|canal|water|pond|рек[аи]|канал|водо|пруд)"),
]
SERVICE_WORDS = [  # what exactly of a school or of healthcare is asked about
    ("kindergarten", r"(kindergarten|детск\w* сад|садик)"), ("pharmacy", r"(pharmac|аптек)"), ("family_doctor", r"(family (doctor|medic)|семейн\w* (врач|медиц))"), ("school", r"(universit|college|университет|вуз)"),
    ("general_school", r"(school|школ)"), ("clinic", r"(hospital|clinic|doctor|health|больниц|клиник|медицин|врач)"),
]
MISSING = [  # subjects ATLAS has no data for
    ("population", r"(population|resident|inhabitant|how many people|demograph|населен|жител|сколько людей|демограф)"),
    ("traffic", r"(traffic|congestion|трафик|пробк|интенсивност\w* движен)"), ("prices", r"(price|rent\b|cost of|цен[аы]\b|стоимост|аренд)"),
    ("air and noise", r"(air quality|pollution|noise|smog|качеств\w* воздух|загрязнен|смог|шум)"), ("crime", r"(crime|преступ)"),
    ("weather and climate", r"(temperature|climate|flood|weather|температур|климат|затоплен|погод)"), ("income", r"(income|salary|gdp|доход|зарплат)"),
]


@dataclass
class Plan:
    intent: str
    steps: list[tuple[str, dict]] = field(default_factory=list)
    subject: str | None = None


def _category(text: str) -> str | None:
    return next((c for c, rx in CATEGORY_WORDS if re.search(rx, text)), None)


def _service(text: str, category: str | None) -> str | None:
    """The service behind the words: a school is not a kindergarten and a doctor is not a pharmacy."""
    return next((s for s, rx in SERVICE_WORDS if re.search(rx, text)), category) if category in ("school", "healthcare") else category


def _stem(name: str) -> str:
    """The distinctive word of a district name, shortened so that Russian case endings still match."""
    words = [w for w in re.findall(r"\w+", name.casefold()) if w not in ("district", "район", "району", "районы", "city", "the")]
    word = max(words, key=len, default="")
    return word[: max(4, len(word) - 2)]


def plan(question: str, ctx: tools.ToolContext) -> Plan:
    text = question.casefold().replace("ё", "е")
    known = tools.districts(ctx)
    named = []
    for _, name, aliases in known:
        if any((s := _stem(a)) and re.search(rf"\b{re.escape(s)}", text) for a in {name, *aliases}):
            named.append(name)
    area = named[0] if named else "selected" if ctx.focus_area and not re.search(r"(whole|entire|all the city|вс[яюе][йм]? (город|област)|всему городу|весь город)", text) else None
    minutes = re.search(r"(\d{1,2})\s*-?\s*(min|мин)", text)
    walk = min(45, max(3, int(minutes[1]))) if minutes else None
    timed = {"minutes": walk} if walk else {}
    category = _category(text)
    service = _service(text, category)

    asks_people = bool(re.search(MISSING[0][1], text)) and ctx.db.scalar(select(exists().where(Dataset.workspace_id == ctx.ws.id, Dataset.active_version_id == Feature.version_id, Feature.category == "population")))
    for subject, rx in MISSING:
        if re.search(rx, text) and not (subject == "population" and asks_people):
            return Plan("unavailable", [("list_datasets", {})], subject)
    if re.search(r"(how (is|was|are|do you|did you).*(calculat|measur|comput)|method|explain how|как (счита|посчит|рассчит|вычисл|измер)|метод)", text):
        kind = ("scenario_comparison" if re.search(r"(scenario|сценари)", text) else "temporal_change" if re.search(r"(change|histor|измен|истори)", text)
                else "building_density" if re.search(r"(densit|плотност|застро)", text) else "green_space" if re.search(r"(green|зелен)", text)
                else "land_use" if re.search(r"(land use|использован)", text) else "facility_coverage" if re.search(r"(coverage|охват)", text) else "accessibility")
        return Plan("method", [("explain_method", {"kind": kind})])
    if re.search(r"(scenarios|сценари)", text) and re.search(r"(\btwo\b|\bboth\b|each other|scenarios (differ|compar)|\bдва\b|\bдвух\b|\bоба\b|между собой|сравни\w* сценарии|сценарии отлича)", text):
        return Plan("plans", [("compare_two_scenarios", timed)])
    if re.search(r"(scenario|сценари|what if|что если|что будет)", text):
        return Plan("scenario", [("compare_scenario", timed)])
    if re.search(r"(data quality|quality of (the )?data|duplicate|(errors?|mistakes?|problems?) in (the )?data|trust|good enough|качеств\w* данн|дубл|повторя|(ошибк\w*|проблем\w*) в данн|доверять|надежн\w* данн)", text):
        return Plan("quality", [("data_quality", {})])
    if re.search(r"(straight line|crow flies|detour|по прямой|напрямик|обход|крюк)", text):
        return Plan("detour", [("straight_or_walked", {"area": area, **timed})])
    if not category and re.search(r"(underserved|(several|many|most|multiple) (kinds of )?(services|facilities)|services at once|нескольк\w+ (вид\w+ )?(услуг|сервис)|недостаточн\w* доступн|многих услуг|сразу .*услуг)", text):
        return Plan("underserved", [("underserved_places", {"area": area, **timed})])
    if category == "school" and re.search(r"(overcrowd|crowded|how full|capacit|pupils|places in|переполн|перегруж|загру[жз]|вместим|не хватает мест|сколько (ученик|мест))", text):
        return Plan("school_load", [("analyse_area", {"kind": "school_load", "area": area})])
    if category in ("park", "school", "healthcare") and re.search(r"(where (should|could|can|to|would)|best place|new (park|school|clinic|hospital)|\bbuild\b|где (\w+ )?(построить|постав|сделать|открыть|лучше|разместить|нужн)|лучш\w* мест|нов\w+ (парк|школ|больниц|клиник|поликлиник)|построить)", text):
        return Plan("places", [("places_for_new", {"category": {"pharmacy": "clinic", "school": "general_school"}.get(service, service), "area": area, **timed})])
    comparing = re.search(r"(compar|versus|\bvs\b|which district|differ|сравн|какой район|в каком районе|отлича)", text)
    if comparing and (len(named) > 1 or (not named and len(known) > 1 and re.search(r"(district|район)", text)) or (len(named) == 1 and ctx.focus_area)):
        areas = named if len(named) > 1 else [*named, "selected"]
        if not named:
            return Plan("districts", [("all_districts", timed)])
        return Plan("compare_areas", [("compare_areas", {"areas": areas, **timed})])
    if re.search(r"(added|removed|changed|new building|since 20|over time|histor|latest (import|data)|добав|измени|исчез|снес|постро|появи|с 20\d\d|за последн|истори)", text):
        return Plan("history", [("changes_over_time", {"category": category or "building", "area": area})])
    reach = re.search(r"(access|within|walk|reach|lack|gap|limited|coverage|near|\bfar\b|from an? |\d+.?(?:min|мин)|shortage|short of|underserved|well.?served|poorly|доступ|обеспечен|дефицит|мало |хвата|пешк|дойти|не хвата|нехват|охват|далеко|рядом|вблизи|пешей)", text)
    if reach and category in ("school", "healthcare", "park", "public_facility", "transit_stop", "public_space"):
        return Plan("coverage", [("service_coverage", {"category": service, "area": area, **timed})])
    if reach and category == "green":
        return Plan("coverage", [("service_coverage", {"category": "park", "area": area, **timed})])
    if reach:
        return Plan("access", [("analyse_area", {"kind": "accessibility", "area": area, **timed})])
    if re.search(r"(densit|built.?up|плотност|застро)", text):
        return Plan("density", [("analyse_area", {"kind": "building_density", "area": area})])
    if re.search(r"(land use|landuse|использован\w* (земл|террит)|функциональн|зонирован)", text):
        return Plan("land_use", [("analyse_area", {"kind": "land_use", "area": area})])
    if re.search(r"(cluster|concentrat|distribut|spread|сосредоточ|распредел|размещ|скоплен)", text) and category:
        return Plan("distribution", [("distribution", {"category": category, "area": area})])
    if re.search(r"(data ?sets?|sources?|what data|licen|набор\w* данных|источник|какие данные|лиценз|актуальн)", text):
        return Plan("datasets", [("list_datasets", {})])
    if re.search(r"(green|зелен)", text):
        return Plan("green", [("analyse_area", {"kind": "green_space", "area": area})])
    if category:
        return Plan("find", [("find_objects", {"category": category, "area": area})])
    if asks_people:
        return Plan("overview", [("analyse_area", {"kind": "district_overview", "area": area, **timed})])
    if re.search(r"(facilit|services|объект|услуг)", text):
        return Plan("access", [("analyse_area", {"kind": "accessibility", "area": area, **timed})])
    if re.search(r"(summar|overview|describe|tell me about|brief|report|обзор|опиши|расскажи|сводк|кратко|характеристик)", text) or named or (area == "selected" and len(text) < 40):
        return Plan("overview", [("analyse_area", {"kind": "district_overview", "area": area, **timed})])
    return Plan("unknown")
