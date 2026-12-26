"""Domain vocabulary in English and Russian: the one place where codes stored in results get their wording.

Results hold codes and numbers only, so an old result can be read in either language and wording can improve without recalculation.
"""
LOCALES = ("en", "ru")

CATEGORIES = {
    "building": ("Buildings", "Здания"), "road": ("Streets", "Улицы"), "path": ("Footpaths", "Пешеходные дорожки"), "park": ("Parks", "Парки"),
    "green": ("Other green areas", "Другая зелень"), "water": ("Water", "Вода"), "landuse": ("Land use", "Использование территории"),
    "school": ("Schools and other education", "Школы и другое образование"), "healthcare": ("Healthcare", "Медицина"),
    "public_facility": ("Public facilities", "Общественные учреждения"), "transit_stop": ("Public transport stops", "Остановки транспорта"),
    "public_space": ("Playgrounds, sports grounds, squares", "Детские и спортивные площадки, площади"), "boundary": ("Boundaries", "Границы"),
    "tree": ("Trees", "Деревья"), "custom": ("Other objects", "Другие объекты"), "population": ("Residents", "Жители"), "transit_route": ("Public transport lines", "Маршруты транспорта"), "mixed": ("Several categories", "Несколько категорий"),
}
SERVICES = {  # parts of a category, see geo/effective.py
    "general_school": ("Schools", "Школы"), "kindergarten": ("Kindergartens", "Детские сады"), "clinic": ("Clinics and hospitals", "Поликлиники и больницы"),
    "family_doctor": ("Family doctors", "Семейные врачи"), "pharmacy": ("Pharmacies", "Аптеки"),
}
NAMES = CATEGORIES | SERVICES
LANDUSE = {
    "residential": ("Residential", "Жилая застройка"), "industrial": ("Industrial", "Промышленность"), "commercial": ("Offices", "Офисы"),
    "retail": ("Shops", "Торговля"), "construction": ("Construction site", "Стройка"), "cemetery": ("Cemetery", "Кладбище"), "military": ("Military", "Военная территория"),
    "garages": ("Garages", "Гаражи"), "religious": ("Religious", "Религиозная территория"), "railway": ("Railway", "Железная дорога"),
    "education": ("Education", "Образование"), "institutional": ("Institutions", "Учреждения"), "farmland": ("Farmland", "Пашня"),
    "allotments": ("Allotments", "Садовые участки"), "brownfield": ("Cleared site", "Расчищенный участок"), "greenfield": ("Undeveloped site", "Незастроенный участок"),
    "depot": ("Depot", "Депо"), "unknown": ("Not stated", "Не указано"), "orchard": ("Orchard", "Сад"), "greenhouse_horticulture": ("Greenhouses", "Теплицы"),
}
METRICS = {
    "area_size": ("Area", "Площадь территории"),
    "building_count": ("Buildings", "Зданий"), "building_footprint_area": ("Building footprint", "Площадь под зданиями"),
    "building_coverage": ("Built-up share", "Доля застройки"), "buildings_per_ha": ("Buildings per hectare", "Зданий на гектар"),
    "building_median_footprint": ("Median building footprint", "Медианная площадь здания в плане"),
    "floor_area_known": ("Floor area, buildings with known storeys", "Площадь этажей, где этажность известна"),
    "classified_area": ("Area with a mapped use", "Площадь с указанным использованием"), "classified_share": ("Share with a mapped use", "Доля с указанным использованием"),
    "unclassified_area": ("Area with no mapped use", "Площадь без указанного использования"), "land_use_kinds": ("Kinds of use", "Видов использования"),
    "green_area": ("Green area", "Площадь зелени"), "green_share": ("Green share", "Доля зелени"), "park_area": ("Park area", "Площадь парков"),
    "park_count": ("Parks", "Парков"), "tree_count": ("Mapped trees", "Деревьев на карте"),
    "object_count": ("Objects", "Объектов"), "objects_per_km2": ("Objects per km²", "Объектов на км²"), "cells_empty_share": ("Cells without objects", "Ячеек без объектов"),
    "top_decile_share": ("Share held by the densest 10% of cells", "Доля в 10% самых плотных ячеек"),
    "nearest_neighbour_distance": ("Mean distance to the nearest neighbour", "Среднее расстояние до ближайшего соседа"),
    "nearest_neighbour_index": ("Nearest neighbour index", "Индекс ближайшего соседа"), "nearest_neighbour_z": ("Deviation from random, z", "Отклонение от случайного, z"),
    "pattern": ("Pattern", "Характер размещения"),
    "facility_count": ("Facilities in the area", "Объектов на территории"), "threshold_distance": ("Walking distance threshold", "Порог расстояния"),
    "threshold_time": ("Walking time threshold", "Порог времени пешком"),
    "buildings_total": ("Buildings checked", "Проверено зданий"), "buildings_covered": ("Buildings within reach", "Зданий в пределах доступности"),
    "buildings_uncovered": ("Buildings out of reach", "Зданий вне доступности"), "cells_total": ("Cells checked", "Проверено ячеек"),
    "cells_covered": ("Cells within reach", "Ячеек в пределах доступности"), "cells_uncovered": ("Cells out of reach", "Ячеек вне доступности"),
    "coverage_share": ("Share within reach", "Доля в пределах доступности"), "median_distance_covered": ("Median distance where reached", "Медианное расстояние, где дойти можно"),
    "median_time_covered": ("Median walk where reached", "Медианное время, где дойти можно"),
    "access_all_share": ("Buildings that reach every service type", "Зданий, откуда доступны все виды услуг"),
    "access_mean_categories": ("Service types within reach, average", "Видов услуг в доступности, в среднем"),
    "access_none_share": ("Buildings that reach none", "Зданий, откуда не доступно ничего"),
    "catchment_area": ("Area within reach", "Площадь доступности"), "buildings_within": ("Buildings within reach", "Зданий в доступности"),
    "facilities_within": ("Facilities within reach", "Объектов в доступности"), "directness": ("Reached share of the ideal circle", "Доля от идеального круга"),
    "network_distance": ("Distance along streets", "Расстояние по улицам"), "straight_distance": ("Straight-line distance", "Расстояние по прямой"),
    "detour_factor": ("Detour factor", "Коэффициент обхода"), "walking_time": ("Estimated walking time", "Расчётное время пешком"),
    "network_length": ("Network length", "Длина сети"), "network_lines": ("Streets and paths used", "Улиц и дорожек в расчёте"), "network_nodes": ("Network nodes", "Узлов сети"),
    "network_components": ("Separate parts", "Отдельных частей"), "network_connected_share": ("Share in the main part", "Доля в главной части"),
    "network_skipped": ("Left out as not walkable", "Исключено как непешеходные"),
    "areas_compared": ("Areas compared", "Сравнено территорий"), "metrics_changed": ("Indicators that changed", "Показателей изменилось"),
    "metrics_unchanged": ("Indicators without change", "Показателей без изменений"), "cells_improved": ("Cells with better access", "Ячеек, где доступность лучше"),
    "cells_worsened": ("Cells with worse access", "Ячеек, где доступность хуже"),
    "buildings_in_improved_cells": ("Buildings in cells with better access", "Зданий в ячейках, где доступность лучше"),
    "buildings_in_worsened_cells": ("Buildings in cells with worse access", "Зданий в ячейках, где доступность хуже"),
    "objects_before": ("Objects in the earlier data", "Объектов в ранних данных"), "objects_after": ("Objects in the later data", "Объектов в поздних данных"),
    "objects_added": ("Added", "Добавлено"), "objects_removed": ("Removed", "Удалено"), "objects_reshaped": ("Outline changed", "Изменён контур"),
    "objects_redrawn": ("Redrawn under a new id", "Перерисовано с новым номером"), "objects_attributes": ("Only attributes changed", "Изменены только свойства"),
    "objects_same": ("Unchanged", "Без изменений"), "mapped_area_before": ("Mapped area, earlier", "Площадь на карте, раньше"),
    "mapped_area_after": ("Mapped area, later", "Площадь на карте, позже"), "disconnected_paths": ("Disconnected paths", "Оторванные дорожки"),
    "access_difference": ("Change in service types within reach", "Изменение числа доступных видов услуг"), "land_use": ("Land use", "Использование территории"),
    "districts_compared": ("Districts compared", "Сравнено районов"),
    "district_building_coverage_min": ("Built-up share, lowest district", "Доля застройки, наименьшая среди районов"), "district_building_coverage_max": ("Built-up share, highest district", "Доля застройки, наибольшая среди районов"),
    "district_green_share_min": ("Green share, lowest district", "Доля зелени, наименьшая среди районов"), "district_green_share_max": ("Green share, highest district", "Доля зелени, наибольшая среди районов"),
    "district_access_all_share_min": ("Reach every service type, lowest district", "Доступны все виды услуг, наименьшая доля среди районов"), "district_access_all_share_max": ("Reach every service type, highest district", "Доступны все виды услуг, наибольшая доля среди районов"),
    "buildings_underserved": ("Underserved buildings", "Зданий с недостаточной доступностью"), "cells_underserved": ("Underserved cells", "Ячеек с недостаточной доступностью"), "underserved_share": ("Underserved share", "Доля с недостаточной доступностью"),
    "missing_at_least": ("Service types out of reach, at least", "Недоступных видов услуг, не меньше"), "underserved_zones": ("Underserved zones", "Зон с недостаточной доступностью"),
    "coverage_straight": ("Within reach in a straight line", "В доступности по прямой"), "coverage_network": ("Within reach along streets", "В доступности по улицам"),
    "buildings_only_straight": ("Buildings near on the map but far on foot", "Зданий, которые близко только по прямой"), "cells_only_straight": ("Cells near on the map but far on foot", "Ячеек, которые близко только по прямой"),
    "people_total": ("Residents", "Жителей"), "people_covered": ("Residents within reach", "Жителей в пределах доступности"), "people_uncovered": ("Residents out of reach", "Жителей вне доступности"),
    "people_coverage_share": ("Share of residents within reach", "Доля жителей в пределах доступности"), "people_access_all_share": ("Residents who reach every service type", "Жителей, которым доступны все виды услуг"),
    "people_underserved": ("Residents of underserved buildings", "Жителей с недостаточной доступностью"), "people_underserved_share": ("Share of residents underserved", "Доля жителей с недостаточной доступностью"),
    "green_per_person": ("Mapped green area per resident", "Зелени на жителя, по карте"), "park_per_person": ("Park area per resident", "Парков на жителя, по карте"),
    "sites_share_before": ("Within reach today", "В доступности сейчас"), "sites_share_after": ("Within reach with the new places", "В доступности с новыми местами"), "sites_found": ("Places found", "Мест найдено"),
    "sites_least_area": ("Free area needed for a place", "Нужно свободной земли на место"), "sites_people_gain": ("Residents who get it within reach", "Жителей, которым станет доступно"),
    "sites_buildings_gain": ("Buildings that get it within reach", "Зданий, откуда станет доступно"), "sites_cells_gain": ("Cells that get it within reach", "Ячеек, откуда станет доступно"),
    "schools_known": ("Schools with a known number of pupils", "Школ с известным числом учеников"), "schools_over": ("Schools with more pupils than places", "Школ, где учеников больше, чем мест"),
    "pupils": ("Pupils", "Учеников"), "places_made": ("Places in schools", "Мест в школах"), "places_lacking": ("Places lacking", "Не хватает мест"), "school_load": ("Pupils per 100 places", "Учеников на 100 мест"),
    "people_on_foot": ("Residents within reach on foot", "Жителей в доступности пешком"), "people_by_transit": ("Residents within reach with public transport", "Жителей в доступности с транспортом"),
    "buildings_on_foot": ("Buildings within reach on foot", "Зданий в доступности пешком"), "buildings_by_transit": ("Buildings within reach with public transport", "Зданий в доступности с транспортом"),
    "transit_lines": ("Lines taken into account", "Учтено маршрутов"), "transit_reach": ("Reach on foot and by transport", "Куда можно добраться"),
    "only_straight_share": ("Near on the map but far on foot", "Близко по прямой, далеко пешком"), "detour_median": ("Median detour factor", "Медианный коэффициент обхода"), "detour_p90": ("Detour factor, worst tenth starts at", "Коэффициент обхода, худшая десятая часть от"),
}
TABLES = {
    "land_use": ("Land use", "Использование территории"), "largest_green": ("Largest green areas", "Крупнейшие зелёные территории"),
    "access_by_category": ("Access by type of service", "Доступность по видам услуг"), "catchment": ("What can be reached", "Что доступно"),
    "coverage_by_district": ("Share within reach by district", "Доля в доступности по районам"),
    "area_comparison": ("Areas side by side", "Территории рядом"), "scenario_comparison": ("Baseline and scenario", "Сейчас и по сценарию"),
    "changes": ("Changes in the scenario", "Изменения в сценарии"), "versions": ("Compared data", "Сравниваемые данные"),
    "plans_comparison": ("Two scenarios side by side", "Два сценария рядом"), "district_profile": ("Districts side by side", "Районы рядом"),
    "fullest_schools": ("The most crowded schools", "Самые переполненные школы"), "load_by_district": ("Schools by district", "Школы по районам"),
    "underserved_zones": ("Zones, the largest first", "Зоны, начиная с крупнейшей"), "sites": ("Places, the most useful first", "Места, начиная с самого полезного"), "transit_reach": ("What can be reached", "Что доступно"), "missing_by_category": ("Out of reach by type of service", "Вне доступности по видам услуг"),
}
COLUMNS = {
    "land_use": ("Use", "Использование"), "objects": ("Objects", "Объектов"), "area": ("Area", "Площадь"), "share": ("Share of the area", "Доля территории"),
    "name": ("Name", "Название"), "category": ("Category", "Категория"), "facilities": ("Facilities considered", "Учтено объектов"),
    "uncovered": ("Out of reach", "Вне доступности"), "coverage_share": ("Within reach", "В доступности"), "median_time": ("Median walk", "Медианное время"), "mean_reachable": ("Reachable, average", "Доступно в среднем"),
    "minutes": ("Time", "Время"), "distance": ("Distance", "Расстояние"), "buildings": ("Buildings", "Зданий"), "metric": ("Indicator", "Показатель"),
    "before": ("Baseline", "Сейчас"), "after": ("Scenario", "Сценарий"), "difference": ("Difference", "Разница"), "change_pct": ("Change", "Изменение"),
    "op": ("Action", "Действие"), "version": ("Version", "Версия"), "observed_on": ("Date of data", "Дата данных"),
    "building_coverage": ("Built-up share", "Доля застройки"), "green_share": ("Green share", "Доля зелени"), "access_all_share": ("Every service type", "Все виды услуг"),
    "people": ("Residents", "Жителей"), "people_share": ("Residents within reach", "Жителей в доступности"), "people_without": ("Residents without it", "Жителей без неё"), "people_per_ha": ("Residents per hectare", "Жителей на гектар"),
    "gain_people": ("Residents it helps", "Скольким жителям поможет"), "gain_buildings": ("Buildings it helps", "Скольким зданиям поможет"), "gain_cells": ("Cells it helps", "Скольким ячейкам поможет"),
    "free_area": ("Free area", "Свободная площадь"), "lat": ("Latitude", "Широта"), "lon": ("Longitude", "Долгота"), "way": ("How", "Как"),
    "schools": ("Schools", "Школ"), "pupils": ("Pupils", "Учеников"), "places_made": ("Places", "Мест"), "places_lacking": ("Places lacking", "Не хватает мест"), "load": ("Pupils per 100 places", "Учеников на 100 мест"),
    "zone": ("No.", "№"), "place": ("District", "Район"), "cells": ("Cells", "Ячеек"), "missing_most": ("Missing most", "Чаще всего нет"), "lacking_share": ("Share of all", "Доля от всех"), "missing_share": ("Of the zone without it", "Без неё в зоне"),
    **{f"access_{c}": (f"Within reach: {NAMES[c][0].lower()}", f"В доступности: {NAMES[c][1].lower()}") for c in (*SERVICES, "school", "healthcare", "park", "public_facility", "transit_stop", "public_space")},
}
VALUES = {
    "clustered": ("Clustered", "Сгруппированы"), "dispersed": ("Evenly spread", "Разнесены равномерно"), "random": ("No significant pattern", "Значимой закономерности нет"),
    "enough": ("Up to 100 pupils per 100 places", "До 100 учеников на 100 мест"), "full": ("101 to 150", "От 101 до 150"), "crowded": ("151 to 200", "От 151 до 200"), "overcrowded": ("More than 200", "Больше 200"),
    "on_foot": ("On foot", "Пешком"), "by_transit": ("On foot and by transport", "Пешком и на транспорте"),
    "add": ("Add", "Добавить"), "modify": ("Change", "Изменить"), "remove": ("Remove", "Убрать"),
    "added": ("Added", "Добавлено"), "removed": ("Removed", "Удалено"), "reshaped": ("Outline changed", "Изменён контур"),
}
ANALYSES = {  # title, what it answers, method
    "district_overview": (("Area overview", "Обзор территории"), ("The main indicators of an area in one pass", "Главные показатели территории за один проход"),
        ("Runs building density, green space, land use and walking access with one set of parameters.", "Считает плотность застройки, зелень, использование территории и пешую доступность с одними параметрами.")),
    "building_density": (("Building density", "Плотность застройки"), ("How much ground is built over, and where", "Сколько земли занято зданиями и где"),
        ("Outlines of buildings are merged so overlaps count once, cut to the area, and divided by its size. A building belongs to the area when a point on its surface is inside. The map shows the same share in hexagonal cells.",
         "Контуры зданий объединяются, чтобы пересечения считались один раз, обрезаются по территории и делятся на её площадь. Здание относится к территории, если точка на его поверхности внутри. На карте та же доля по шестиугольным ячейкам.")),
    "land_use": (("Land use", "Использование территории"), ("What the land is used for, as far as it is mapped", "Как используется земля, насколько это отмечено на карте"),
        ("Polygons of each kind of use are merged and cut to the area. Areas with no mapped use are shown as such and not assigned to any kind.",
         "Полигоны каждого вида использования объединяются и обрезаются по территории. Земля без указанного использования показывается отдельно и ни к чему не относится.")),
    "green_space": (("Green space", "Зелёные территории"), ("How much green there is and which places hold it", "Сколько зелени и где она"),
        ("Parks, gardens, lawns and woods are merged so overlaps count once, cut to the area, and divided by its size.",
         "Парки, сады, газоны и рощи объединяются, чтобы пересечения считались один раз, обрезаются по территории и делятся на её площадь.")),
    "spatial_distribution": (("Distribution", "Размещение объектов"), ("Where objects concentrate and where they are missing", "Где объекты сосредоточены, а где их нет"),
        ("Objects are counted in hexagonal cells. The Clark–Evans nearest neighbour index compares the mean distance between neighbours with that of a random pattern; a verdict is given only for 30 or more objects and |z| above 1.96.",
         "Объекты считаются по шестиугольным ячейкам. Индекс ближайшего соседа Кларка — Эванса сравнивает среднее расстояние между соседями со случайным размещением; вывод даётся только при 30 и более объектах и |z| больше 1,96.")),
    "school_load": (("How full the schools are", "Загрузка школ"), ("Which schools have more pupils than places, and in which districts", "В каких школах учеников больше, чем мест, и в каких районах"),
        ("The number of pupils of every school is divided by the number of places it was built for. Only schools whose data has both numbers count. Places lacking are added up over the full schools; free places of other schools do not make up for them.",
         "Число учеников каждой школы делится на число мест, на которое она построена. Учитываются только школы, у которых в данных есть оба числа. Нехватка мест складывается по переполненным школам; свободные места в других школах её не уменьшают.")),
    "facility_coverage": (("Service coverage", "Охват услугами"), ("Which buildings are within reach of one kind of service", "Какие здания обслуживает один вид услуг"),
        ("For every building, the distance to the nearest facility is measured along streets and paths, or in a straight line if chosen, and compared with the threshold. Facilities just outside the area are included.",
         "Для каждого здания измеряется расстояние до ближайшего объекта по улицам и дорожкам, либо по прямой, если так выбрано, и сравнивается с порогом. Объекты сразу за границей территории учитываются.")),
    "accessibility": (("Walking access", "Пешая доступность"), ("How many kinds of services each place can reach on foot", "Сколько видов услуг доступно пешком из каждого места"),
        ("For every building, the nearest facility of each kind is found along the pedestrian network. The score is the number of kinds within the time threshold; every kind weighs the same.",
         "Для каждого здания по пешеходной сети находится ближайший объект каждого вида. Оценка равна числу видов в пределах порога времени; у всех видов одинаковый вес.")),
    "catchment": (("Catchment", "Зона доступности"), ("What can be reached on foot from a point", "Куда можно дойти пешком из точки"),
        ("Shortest paths are found from the point along the pedestrian network up to each time limit. Buildings and facilities are counted along the network; the outline is the reached streets widened by 40 m.",
         "От точки по пешеходной сети ищутся кратчайшие пути до каждого предела времени. Здания и объекты считаются по сети; контур на карте — это пройденные улицы, расширенные на 40 м.")),
    "route": (("Route", "Маршрут"), ("The shortest walk between two points", "Кратчайший пеший путь между двумя точками"),
        ("Dijkstra's shortest path on the pedestrian network. Time is distance divided by the walking speed.", "Кратчайший путь по алгоритму Дейкстры в пешеходной сети. Время равно расстоянию, делённому на скорость ходьбы.")),
    "network_check": (("Network check", "Проверка сети"), ("Whether streets and paths join into one network", "Соединены ли улицы и дорожки в одну сеть"),
        ("Streets and paths are joined where they share a point; connected parts are counted and measured.", "Улицы и дорожки соединяются в общих точках; связные части подсчитываются и измеряются.")),
    "area_comparison": (("Area comparison", "Сравнение территорий"), ("The same indicators for several areas", "Одни и те же показатели для нескольких территорий"),
        ("Every area is measured by the same methods with the same parameters. Facilities outside an area but within walking distance are included.",
         "Каждая территория измеряется одними методами с одними параметрами. Объекты за границей, но в пешей доступности, учитываются.")),
    "scenario_comparison": (("Scenario comparison", "Сравнение со сценарием"), ("What a scenario changes against the baseline", "Что меняет сценарий по сравнению с текущим состоянием"),
        ("The same calculations run twice: on current data and on the data with the changes of the scenario applied. The map shows cells where the number of kinds of services within reach differs.",
         "Одни и те же расчёты выполняются дважды: на текущих данных и на данных с изменениями сценария. На карте показаны ячейки, где число доступных видов услуг отличается.")),
    "temporal_change": (("Change over time", "Изменения во времени"), ("What differs between two dated versions of a dataset", "Чем отличаются две датированные версии набора данных"),
        ("Objects are matched by their id in the source. Unmatched pairs that overlap by half or more are treated as the same object drawn again.",
         "Объекты сопоставляются по номеру в источнике. Пары без совпадения номера, которые перекрываются наполовину и больше, считаются одним перерисованным объектом.")),
    "district_profile": (("District profile", "Профиль районов"), ("How the districts of the city differ", "Чем отличаются районы города"),
        ("Every named district is cut to the area and measured with the same rules: merged outlines of buildings and greenery divided by the size of the district, and the share of its buildings that reach each kind of service on foot. Built-up share is not population density.",
         "Каждый район с названием обрезается по территории и измеряется по одним правилам: объединённые контуры зданий и зелени делятся на площадь района, и считается доля его зданий, откуда пешком доступен каждый вид услуг. Доля застройки не равна плотности населения.")),
    "underserved": (("Underserved places", "Недостаточная доступность"), ("Where people walk too far to several services at once", "Где далеко идти сразу до нескольких видов услуг"),
        ("A building is underserved when at least the chosen number of kinds of services is out of reach along the pedestrian network. Neighbouring cells where at least half of the buildings are underserved are joined into zones, ranked by the number of residents, or of such buildings where residents are not known.",
         "Здание попадает в расчёт, если по пешеходной сети недоступно хотя бы выбранное число видов услуг. Соседние ячейки, где таких зданий не меньше половины, объединяются в зоны; зоны упорядочены по числу жителей, а если оно неизвестно, по числу таких зданий.")),
    "site_search": (("Where to build", "Где построить"), ("Which places would bring a park, a school or a clinic to the most people", "Где новый парк, школа или больница помогут большему числу людей"),
        ("The city is divided into squares of 120 m. A square is a candidate when enough land in it is free of mapped buildings, streets, water, parks and institutions. For each candidate the residents who have no such service within a walk today and would get one are counted along the pedestrian network. The best place is taken, its residents are set aside, and the search repeats.",
         "Город делится на квадраты по 120 м. Квадрат подходит, если в нём достаточно земли, на которой по карте нет зданий, улиц, воды, парков и учреждений. Для каждого места по пешеходной сети считаются жители, у которых сейчас такой услуги рядом нет, а с новым местом будет. Берётся лучшее место, его жители вычитаются, и поиск повторяется.")),
    "transit_reach": (("On foot and by bus", "Пешком и на автобусе"), ("How far one gets from a point with public transport", "Куда можно добраться из точки с транспортом"),
        ("Lines are joined to the pedestrian network at mapped stops within 40 m, or every 450 m where stops are not mapped. Time is the walk, the wait, the ride at an average speed and the walk from the stop. Changing lines costs a new wait. A line runs both ways unless the data gives each direction its own line.",
         "Маршруты соединяются с пешеходной сетью на остановках в пределах 40 м, а где остановок на карте нет, через каждые 450 м. Время складывается из пути до остановки, ожидания, поездки со средней скоростью и пути от остановки. При пересадке ожидание считается снова. По маршруту можно ехать в обе стороны, если в данных нет отдельной линии для каждого направления.")),
    "detour": (("Straight line and real walk", "По прямой и пешком"), ("How much a straight line overstates access", "Насколько расстояние по прямой завышает доступность"),
        ("For every building, the distance to the nearest facility is measured twice: in a straight line and along the pedestrian network. The detour factor is their ratio for buildings farther than 50 m from the facility. The map shows the share of buildings that are within the threshold only in a straight line.",
         "Для каждого здания расстояние до ближайшего объекта измеряется дважды: по прямой и по пешеходной сети. Коэффициент обхода — их отношение для зданий дальше 50 м от объекта. На карте доля зданий, которые попадают в порог только по прямой.")),
    "plans_comparison": (("Two scenarios", "Два сценария"), ("How two scenarios differ in the same indicators", "Чем два сценария отличаются по одним показателям"),
        ("The same calculations run on both scenarios with the same parameters. The difference is the second minus the first. The map shows cells where the number of kinds of services within reach differs.",
         "Одни и те же расчёты с одними параметрами выполняются для обоих сценариев. Разница равна второму минус первый. На карте ячейки, где число доступных видов услуг отличается.")),
}
LIMITATIONS = {
    "footprint_not_population": ("Building density says nothing about how many people live or work there.", "Плотность застройки не говорит о том, сколько людей там живёт или работает."),
    "levels_partial": ("The number of storeys is known for {pct}% of the footprint area; floor area covers only that part.", "Этажность известна для {pct}% площади зданий в плане; площадь этажей посчитана только по ним."),
    "buildings_without_outline": ("{n} buildings are mapped as points and have no footprint.", "Зданий, отмеченных точкой без контура: {n}."),
    "land_use_unclassified": ("{pct}% of the area has no mapped land use.", "Для {pct}% территории использование на карте не указано."),
    "land_use_overlap": ("Kinds of use overlap on {pct}% of the area, so their shares add up to more than the total.", "Виды использования пересекаются на {pct}% территории, поэтому сумма долей больше общей."),
    "green_mapped_only": ("Only mapped green areas count. Street trees and private yards are usually not mapped.", "Учтена только зелень, отмеченная на карте. Уличные деревья и дворы обычно не отмечены."),
    "no_population_data": ("There is no population dataset, so no figure per resident is given.", "Данных о населении нет, поэтому показатели на жителя не считаются."),
    "nni_no_edge_correction": ("The nearest neighbour index has no edge correction and leans towards 'evenly spread' near the border.", "Индекс ближайшего соседа посчитан без поправки на границы и у края слегка завышен."),
    "sample_too_small": ("{n} objects are too few for a statistical verdict; 30 are needed.", "Объектов: {n}. Для статистического вывода мало, нужно не меньше 30."),
    "network_model": ("Walking distance follows mapped streets and paths. Missing paths, slopes, crossings and waiting at lights are not considered.", "Расстояние пешком считается по отмеченным улицам и дорожкам. Неотмеченные проходы, уклоны, переходы и ожидание на светофорах не учитываются."),
    "origins_off_network": ("{n} buildings are more than 100 m from any mapped street or path and count as out of reach.", "Зданий дальше 100 м от любой отмеченной улицы или дорожки: {n}. Они считаются вне доступности."),
    "straight_line": ("Straight-line distance is shorter than the real walk.", "Расстояние по прямой короче настоящего пути."),
    "facility_no_capacity": ("A facility counts when it is on the map; its capacity, opening hours and admission rules are not known.", "Объект учитывается, если он есть на карте; его вместимость, часы работы и правила приёма неизвестны."),
    "school_numbers": ("The numbers of pupils and places are those of the source. It does not say when they were counted, and buildings opened later are not in them.", "Число учеников и мест взято из источника. Он не указывает, когда их считали, и корпуса, открытые позже, в них не входят."),
    "schools_unknown": ("Schools without a known number of pupils or places: {n}. They are not in this calculation.", "Школ, где число учеников или мест неизвестно: {n}. В расчёт они не вошли."),
    "extent_edge": ("Facilities beyond the edge of the workspace are not known, so access near the edge may be understated.", "Объекты за краем рабочей области неизвестны, поэтому у края доступность может быть занижена."),
    "buildings_not_people": ("Shares count buildings, not residents: a house and an apartment block weigh the same.", "Доли считаются по зданиям, а не по жителям: частный дом и многоэтажка весят одинаково."),
    "population_estimate": ("Residents are an estimate, not a census: {n} people of the population grid are spread over dwellings in proportion to their floor area. New housing in a scenario does not add residents.", "Число жителей — это оценка, а не перепись: {n} человек из сетки населения распределены по жилым домам пропорционально площади этажей. Новое жильё в сценарии жителей не добавляет."),
    "population_unplaced": ("{n} people of the grid live where no dwelling is mapped; they are not counted.", "Жителей сетки, рядом с которыми на карте нет жилых домов: {n}. Они не учтены."),
    "sites_ownership": ("Free means only that nothing is mapped there. It is often a yard. Who owns the land, its slope, pipes and city plans are not known, so every place must be checked on site.", "«Свободно» значит только, что на карте там ничего нет. Часто это двор. Чья это земля, какой рельеф, трубы и планы города, неизвестно, поэтому каждое место нужно проверять на месте."),
    "sites_among_left": ("Given places without a result: {n}. There is too little free land on the map, they lie outside the area, or nobody new would be close to them.",
                         "Заданных мест без результата: {n}. На них по карте мало свободной земли, они вне территории или никому не станет ближе."),
    "sites_search_cut": ("The search stopped after {n} places; a slightly better one may exist.", "Поиск остановлен после {n} проверенных мест; возможно, есть место чуть лучше."),
    "transit_known_lines": ("The {n} lines in the data are counted, and no others. There is no timetable: the wait and the speed are the same for every line without an interval. Rare lines therefore look better than they are, and streets with many lines worse.", "Учтены только маршруты из данных: {n}. Расписания нет: ожидание и скорость одинаковы для всех маршрутов без интервала, поэтому редкие маршруты выглядят лучше, чем на деле, а улицы, где маршрутов много, хуже."),
    "no_buildings_cells_used": ("No buildings are mapped here, so the centres of map cells are used as starting points.", "Зданий на карте нет, поэтому отправными точками служат центры ячеек."),
    "category_missing": ("No data for the category: {category}. It was left out.", "Нет данных по категории: {category}. Она не учтена."),
    "block_unavailable": ("Not calculated, no data: {block}.", "Не посчитано, нет данных: {block}."),
    "catchment_outline": ("The outline on the map is an illustration; counts come from the network itself.", "Контур на карте условный; подсчёты сделаны по самой сети."),
    "not_navigation": ("An estimate for planning, not directions for a traveller.", "Это оценка для планирования, а не указания для прохожего."),
    "path_not_joined": ("Ends of new paths with no street within 30 m: {n}. They are not connected to the network.", "Концов новых дорожек, рядом с которыми нет улицы в 30 м: {n}. С сетью они не соединены."),
    "area_clipped": ("{pct}% of the chosen area lies outside the workspace and was not measured.", "{pct}% выбранной территории лежит за пределами рабочей области и не измерено."),
    "one_area_clipped": ("{name}: {pct}% lies outside the workspace and was not measured.", "{name}: {pct}% лежит за пределами рабочей области и не измерено."),
    "synthetic_data": ("Some of the data is synthetic demonstration data, not observations.", "Часть данных синтетическая, для демонстрации, это не наблюдения."),
    "undated_sources": ("Some sources have no date of the data.", "У части источников не указана дата данных."),
    "hypothetical": ("Modeled result under the selected assumptions. It is not a forecast.", "Модельный результат при выбранных допущениях. Это не прогноз."),
    "stale_target": ("{n} changes refer to objects that are missing from the current data and had no effect.", "Изменений, которые относятся к объектам, отсутствующим в текущих данных: {n}. Они не подействовали."),
    "scenario_empty": ("The scenario has no changes yet.", "В сценарии пока нет изменений."),
    "change_is_in_data": ("This is change in the data. An added outline may be a new building or an old one that was mapped later.", "Это изменения в данных. Добавленный контур может быть новым зданием или старым, которое отметили позже."),
    "map_truncated": ("The map shows {n} of the changes, as many of every kind as possible; the figures cover all of them.", "На карте показана часть изменений ({n}), поровну каждого вида, насколько это возможно; в подсчётах учтены все."),
    "districts_cut": ("Only the {n} largest of {total} districts are shown.", "Показаны {n} крупнейших районов из {total}."),
    "different_data": ("The two scenarios were saved on different versions of the data, so a part of the difference may come from the data.", "Сценарии сохранены на разных версиях данных, поэтому часть разницы может идти от данных."),
}
ASSUMPTIONS = {"walking_speed": ("Walking speed {kmh} km/h on every street", "Скорость ходьбы {kmh} км/ч на всех улицах"),
    "shares_of_people": ("Shares of access are shares of residents, not of buildings", "Доли доступности посчитаны по жителям, а не по зданиям"),
    "sites_among": ("Only the given places are compared: {n}.", "Сравниваются только заданные места: {n}."),
    "sites_avoided": ("Places turned down by a person and left out: {n}.", "Мест, которые человек посмотрел и отклонил: {n}. Рядом с ними ничего не предлагается."),
    "site_rule": ("A place needs at least {ha} ha of free land", "Для места нужно не меньше {ha} га свободной земли"),
    "transit_speed": ("Average speed of a vehicle {kmh} km/h; the wait is {wait} min where the line has no interval, otherwise half of the interval", "Средняя скорость транспорта {kmh} км/ч; ожидание {wait} мин, если у маршрута нет интервала, иначе половина интервала"),
    "underserved_rule": ("A building is called underserved when at least {n} of {total} kinds of services are out of reach. This rule is a setting, not a planning norm.", "Здание считается зданием с недостаточной доступностью, если недоступны хотя бы {n} из {total} видов услуг. Это настройка расчёта, а не градостроительная норма."),
}
COMPLETENESS = {
    "building_levels": ("Footprint area with known storeys", "Площадь зданий с известной этажностью"), "land_use_classified": ("Area with a mapped use", "Территория с указанным использованием"),
    "network_connected": ("Network in one connected part", "Сеть в одной связной части"),
    "districts_cover": ("Area covered by the districts", "Территория, покрытая районами"),
}
BLOCKS = {"buildings": ("building density", "плотность застройки"), "green": ("green space", "зелёные территории"), "land_use": ("land use", "использование территории"), "access": ("walking access", "пешая доступность")}
UNITS = {"m2": ("m²", "м²"), "ha": ("ha", "га"), "km2": ("km²", "км²"), "m": ("m", "м"), "km": ("km", "км"), "min": ("min", "мин"), "pct": ("%", "%"), "per_ha": ("per ha", "на га"), "per_km2": ("per km²", "на км²"), "pp": ("pp", "п. п.")}


def _i(lang: str) -> int:
    return 1 if lang == "ru" else 0


def _get(table: dict, key: str, lang: str) -> str:
    return table[key][_i(lang)] if key in table else key.replace("_", " ")


def category(key: str, lang: str) -> str:
    return _get(NAMES, key, lang)


def landuse(key: str, lang: str) -> str:
    return _get(LANDUSE, key, lang) if key in LANDUSE else _get(CATEGORIES, key, lang)


def metric(key: str, lang: str, params: dict | None = None) -> str:
    if key.startswith("access:"):
        return ("Within reach: {}", "В доступности: {}")[_i(lang)].format(category(key[7:], lang).lower())
    if key.startswith("people:"):
        return ("Residents within reach: {}", "Жителей в доступности: {}")[_i(lang)].format(category(key[7:], lang).lower())
    label = _get(METRICS, key, lang)
    cat = (params or {}).get("category")
    return f"{label}: {category(cat, lang).lower()}" if cat else label


def analysis(kind: str, lang: str) -> dict:
    title, question, method = ANALYSES[kind]
    return {"title": title[_i(lang)], "question": question[_i(lang)], "method": method[_i(lang)]}


def limitation(item: dict, lang: str) -> str:
    params = dict(item.get("params") or {})
    if "category" in params:
        params["category"] = category(params["category"], lang).lower()
    if "block" in params:
        params["block"] = _get(BLOCKS, params["block"], lang)
    if lang == "ru":
        params = {k: str(v).replace(".", ",") if isinstance(v, float) else v for k, v in params.items()}
    params = {k: number(v, lang) if isinstance(v, int) and v >= 10_000 else v for k, v in params.items()}
    return _get(LIMITATIONS, item["code"], lang).format(**params)


def assumption(item: dict, lang: str) -> str:
    return _get(ASSUMPTIONS, item["code"], lang).format(**{k: str(v).replace(".", ",") if lang == "ru" else v for k, v in item["params"].items()})


def value(key: str, lang: str) -> str:
    return _get(VALUES, key, lang)


def localize(result: dict | None, lang: str) -> dict | None:
    """Add labels to a stored result without changing its numbers."""
    if not result:
        return result
    out = dict(result)
    out["metrics"] = [{**m, "label": metric(m["key"], lang, m.get("params")), "text": value(m["value"], lang) if m["unit"] == "pattern" and m["value"] else None}
                      for m in result.get("metrics", [])]
    tables = []
    for t in result.get("tables", []):
        columns = [{**c, "label": c["key"] if c["unit"] == "value" and c["key"] not in COLUMNS else (
            _get(COLUMNS, c["key"], lang) if c["key"] in COLUMNS else category(c["key"], lang))} for c in t["columns"]]
        rows = [[_cell(v, c["unit"], lang) for v, c in zip(r, t["columns"])] for r in t["rows"]]
        tables.append({**t, "title": _get(TABLES, t["key"], lang), "columns": columns, "rows": rows})
    out["tables"] = tables
    out["limitations"] = [{**x, "text": limitation(x, lang)} for x in result.get("limitations", [])]
    out["assumptions"] = [{**x, "text": assumption(x, lang)} for x in result.get("assumptions", [])]
    out["completeness"] = [{**x, "label": _get(COMPLETENESS, x["key"], lang)} for x in result.get("completeness", [])]
    return out


def _cell(v, unit: str, lang: str):
    if unit == "metric":
        return {**v, "label": metric(v["key"], lang, v.get("params"))}
    if v is None:
        return None
    if unit == "category":
        return {"key": v, "label": category(v, lang)}
    if unit == "landuse":
        return {"key": v, "label": landuse(v, lang)}
    if unit in ("op", "value_name"):
        return {"key": v, "label": value(v, lang)}
    return v


# ——— numbers in prose and reports
def number(v: float, lang: str, digits: int = 0) -> str:
    s = f"{v:,.{digits}f}"
    return s.replace(",", "\u202f").replace(".", ",") if lang == "ru" else s


def quantity(v, unit: str, lang: str, signed: bool = False) -> str:
    """A value with its unit in readable size: 1,291,790 m2 is written as 129.2 ha."""
    if v is None:
        return "—"
    if isinstance(v, str):
        return value(v, lang)
    sign = "+" if signed and v > 0 else "−" if v < 0 else ""
    a = abs(v)
    if unit == "m2":
        a, unit, d = (a / 1e6, "km2", 2) if a >= 1e7 else (a / 1e4, "ha", 1 if a >= 1e5 else 2) if a >= 1e4 else (a, "m2", 0)
    elif unit == "m":
        a, unit, d = (a / 1000, "km", 1) if a >= 10_000 else (a / 1000, "km", 2) if a >= 1000 else (a, "m", 0)
    elif unit == "degree":
        d = 5
    elif unit == "min":
        d = 0 if float(a).is_integer() else 1
    elif unit in ("pct", "pp", "decimal", "per_km2"):
        d = 2 if unit == "pp" and 0 < a < 0.1 else 1  # a small change must not read as "+0.0"
    elif unit in ("count_of", "per_ha", "ratio"):
        d = 2
    else:
        d = 0 if float(a).is_integer() else 1
    text = f"{sign}{number(a, lang, d)}"
    if unit not in UNITS:
        return text
    return text + ("" if unit == "pct" and lang == "en" else "\u00a0") + _get(UNITS, unit, lang)


# ——— data quality: what a rule found, why it matters, what its correction does
QUALITY = {
    "empty_geometry": (("Empty shape", "Пустая геометрия"), ("The object has no place on the map, so no calculation can use it.", "У объекта нет места на карте, расчёты его не видят."), ("Leave these objects out", "Убрать такие объекты")),
    "wrong_shape": (("Unusual shape for the category", "Необычная форма для категории"), ("For example a street drawn as a point. Areas and lengths of such objects are not counted.", "Например, улица отмечена точкой. Площадь и длина таких объектов не считаются."), None),
    "tiny": (("Too small to be real", "Слишком маленький объект"), ("An area under 2 m² or a line under 0.5 m is usually a slip of the hand.", "Площадь меньше 2 м² или линия короче 0,5 м обычно получаются случайно."), None),
    "huge": (("Unusually large building", "Необычно большое здание"), ("One outline is larger than 15 ha. It may be a whole block or a territory.", "Один контур больше 15 га. Возможно, это целый квартал или территория."), None),
    "overlapping_buildings": (("Buildings on top of each other", "Здания накладываются друг на друга"), ("More than half of the smaller outline lies on another building. The built-up area counts the ground once, the number of buildings counts both.", "Больше половины меньшего контура лежит на другом здании. В площади застройки земля учтена один раз, в числе зданий оба."), None),
    "same_geometry": (("Repeated objects", "Повторяющиеся объекты"), ("The same shape in the same category occurs more than once, so counts are too high.", "Одна и та же форма в одной категории встречается несколько раз, поэтому количество завышено."), ("Keep one object of each group", "Оставить по одному объекту")),
    "repeated_ref": (("Repeated identifier", "Повторяющийся номер"), ("Two objects share one identifier, so versions cannot be compared reliably.", "У двух объектов один номер, поэтому версии нельзя надёжно сравнить."), None),
    "swapped_coordinates": (("Latitude and longitude are swapped", "Широта и долгота перепутаны"), ("The object falls into the city only when its coordinates change places.", "Объект попадает в город, только если поменять координаты местами."), ("Put the coordinates in the right order", "Поставить координаты в правильном порядке")),
    "outside_workspace": (("Outside the city", "За пределами города"), ("The object is outside the area of the workspace and takes no part in the calculations.", "Объект лежит за пределами рабочей области и в расчётах не участвует."), ("Leave these objects out", "Убрать такие объекты")),
    "no_ref": (("No identifier", "Нет номера"), ("Without an identifier an object is matched between versions only by its shape.", "Без номера объект в разных версиях можно узнать только по форме."), None),
    "no_name": (("No name", "Нет названия"), ("Parks, schools, clinics and districts are shown and compared by name.", "Парки, школы, больницы и районы показываются и сравниваются по названию."), None),
    "untidy_name": (("Extra spaces in the name", "Лишние пробелы в названии"), ("Such a name is not found by an exact search and sorts wrongly.", "Такое название не находит точный поиск, и оно встаёт не на своё место в списке."), ("Remove the extra spaces", "Убрать лишние пробелы")),
    "garbled_text": (("Unreadable text", "Нечитаемый текст"), ("The name was probably saved in another encoding.", "Название, вероятно, сохранено в другой кодировке."), None),
    "unreadable_levels": (("Number of storeys cannot be read", "Этажность не читается"), ("The floor area of these buildings is not calculated.", "Площадь этажей этих зданий не считается."), None),
    "no_attributes": (("Nothing but a shape", "Только форма, без свойств"), ("There is no name, no kind and no property.", "Нет ни названия, ни вида, ни других свойств."), None),
    "no_date": (("No date of the data", "Не указана дата данных"), ("Without a date the version cannot take part in a comparison over time.", "Без даты версию нельзя сравнить с другой во времени."), None),
    "old_data": (("Old data", "Старые данные"), ("The data describes the city more than three years ago.", "Данные описывают город больше трёх лет назад."), None),
    "no_license": (("No licence", "Не указана лицензия"), ("It is unclear whether the data may be published.", "Непонятно, можно ли публиковать эти данные."), None),
    "no_provider": (("No source", "Не указан источник"), ("Nobody can check where the data comes from.", "Нельзя проверить, откуда взяты данные."), None),
    "crs_assumed": (("Coordinate system not recorded", "Система координат не записана"), ("The file did not say it and the import assumed longitude and latitude.", "В файле её не было, и при загрузке приняты долгота и широта."), None),
    "rejected_records": (("Records left out at import", "Записи, не принятые при загрузке"), ("The import log says why each one was refused.", "Причина по каждой записи есть в журнале загрузки."), None),
    "repaired_records": (("Shapes repaired at import", "Контуры, исправленные при загрузке"), ("Outlines that crossed themselves were rebuilt. The import log lists them.", "Контуры, которые пересекали сами себя, перестроены. Список есть в журнале загрузки."), None),
}


def quality(code: str, lang: str) -> dict:
    title, why, correction = QUALITY[code]
    return {"title": title[_i(lang)], "why": why[_i(lang)], "correction": correction[_i(lang)] if correction else None}
