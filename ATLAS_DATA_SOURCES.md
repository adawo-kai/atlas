# Data sources

## Demonstration city

| Data | Source | Date | Licence |
| --- | --- | --- | --- |
| Buildings, parks and green areas, schools, healthcare, public facilities | OpenStreetMap through the Overpass API | 25 December 2026 and the state on 25 December 2020 | ODbL 1.0 |
| Streets and paths, land use, water, playgrounds and squares, bus stops, districts | OpenStreetMap through the Overpass API | 25 December 2026 | ODbL 1.0 |

Area: 42.850–42.890° N, 74.570–74.630° E, the centre of Bishkek, about 22 km².
Made with `scripts/demo_data/fetch.py` and `convert.py`. Names of the people who edited the map are not carried over.

**Changed by ATLAS:** some names that exist in the source only in the local language are shown translated (list in `backend/atlas/demo/build.py`); the original name stays in the attributes. Geometry and other attributes are as in the source, apart from repairs listed in the import journal.

**What to keep in mind**

- The map is made by volunteers. What nobody has drawn is missing.
- The difference between 2020 and 2026 mixes real construction with better mapping.
- Only part of the buildings have a number of storeys (40% of the footprint area).
- Land use is given for 37.5% of the area.
- Districts are clipped by the edge of the extract.

**Hypothetical:** the scenario "Two new neighbourhood parks". The plots were chosen by geometry only. Ownership, rules and costs were not checked. The interface says so.

There are no synthetic datasets in the demonstration. The synthetic city used by the tests exists only in the test database.

## All of Bishkek

| Data | Source | Date | Licence |
| --- | --- | --- | --- |
| Buildings, parks and green areas, schools, healthcare, public facilities | OpenStreetMap, file of Kyrgyzstan from download.geofabrik.de | 25 December 2026 and 1 January 2021 | ODbL 1.0 |
| Streets and paths, land use, water, playgrounds and squares, bus stops, trees, the border of the city and its districts | the same | 25 December 2026 | ODbL 1.0 |

187,874 objects in use, 150,670 of them buildings; 137,640 buildings lie inside the border of the city (408.8 km²). Around the city a margin of 1.5 km is kept, so that a school just
behind the border counts for the people who live at it. The data is not in git; it is made again with:

```
python scripts/osm_city/extract.py 8493930 <folder> <kyrgyzstan-now.osm.pbf> <date> [<kyrgyzstan-then.osm.pbf> <date>]
python scripts/osm_city/load.py <folder> "Бишкек, весь город"
```

Any other city works the same way: the first number is its relation in OpenStreetMap.

**Checked against the demonstration of the centre**, which was read in another way from another server: seven of eight datasets are identical object by object, 7 of about 14,220 buildings differ.

**What to keep in mind**

- The four districts in OpenStreetMap cover 231 km² of the 408.8 km² of the city. The rest belongs to no mapped district, so figures by district do not add up to the city.
- The file of 2021 had no checksum on the server, the file of 2026 matched its checksum.
- "Whole city" in the choice of a study area means the border of the city when it is mapped. The margin only serves to count services just behind the border.
- 125 parks in the city are what people have mapped as parks; many green yards are not mapped.

## Residents (WorldPop)

- **Source.** WorldPop, University of Southampton, R2025A v1, year 2026, cells of about 100 m, "constrained" (people only where buildings are). Licence CC BY 4.0. File: `https://data.worldpop.org/GIS/Population/Global_2015_2030/R2025A/2026/KGZ/v1/100m/constrained/kgz_pop_2026_CN_100m_R2025A_v1.tif`.
- **It is a model, not a census.** The cells of the city add up to 1,364,121 people; the statistics committee gave 1,382,500 for 1 October 2026 (24.kg). Close for the city, but a single cell may be far off.
- **How it is used.** People of a cell are spread over its dwellings in proportion to floor area. Where the number of floors is not mapped (82% of the built area), the median of similar buildings is taken. People of cells without a dwelling go to the nearest one within 300 m, the rest is not counted: 27,922 in the whole area. After that 1,345,492 people live in the buildings inside the border.
- **What it is not.** No names, no ages, nothing about a household. Only a number for a cell of 100 m.

```
uv run --no-project --with rasterio --with shapely python scripts/osm_city/extra.py people <folder> <population.tif> 2026-07-01
python scripts/osm_city/extra.py add <folder> "Бишкек, весь город"
```

## Schools, kindergartens, family doctors

| Data | Source | Read on | Licence |
| --- | --- | --- | --- |
| 130 general schools, 6 special schools, 102 kindergartens; pupils and places of 84 schools | the open list of the city hall (e-meria.kg), news of the city hall, Kaktus, 24.kg, Kabar and open.kg for the newest ones | 27 December 2026 | **not stated** |
| 55 places of family medicine | the open directory of the family medicine centres and 24.kg; private telephone numbers were not used | 27 December 2026 | **not stated** |

```
python scripts/osm_city/bishkek_services.py make <folder>
python scripts/osm_city/bishkek_services.py load <folder> "Бишкек, весь город"
```

- **Why.** In OpenStreetMap "school" also holds kindergartens, universities, courses and driving schools, and "healthcare" is mostly pharmacies and laboratories. Counting them together made the city look better than it is: 389,000 residents farther than 10 minutes from a school became 565,637, 519,000 without a clinic became 723,003.
- `load` makes a new version of the dataset of services. The former version stays and can be made active again.
- The list has no date. Its field `yearConstruction` holds the number of places (read from how the site itself uses it). New buildings may be missing, so the real lack of places may be smaller.
- Four schools of the list were not found on the map. About 15 addresses of doctors and 3 new schools are placed approximately (`approx`).

## Land in other use

`python scripts/osm_city/extra.py taken <folder> <country.osm.pbf> <date>`: markets, prisons, car parks, petrol stations, substations and railway lines of OpenStreetMap (1,132 objects). "Where to build" does not propose anything on them.

## Bus lines

| Data | Source | Read on | Licence |
| --- | --- | --- | --- |
| 178 lines of buses, electric buses and minibuses, city and suburbs, each direction on its own | the open map of the city hall, [e-meria.kg/transport-map](https://e-meria.kg/transport-map) | 27 December 2026 | **not stated** |

```
python scripts/osm_city/bishkek_bus.py <folder>
python scripts/osm_city/extra.py add <folder> "Бишкек, весь город"
```

- The list and the course of the lines are given by the site to any visitor. The places of vehicles are behind a check against robots: they are not read.
- **No licence is stated.** The data serves on this computer. Before anything made from it is published, ask `cdt@meria.kg`. The files are not in git.
- Checked: every line lies on the streets of OpenStreetMap (97 to 100% of its length within 25 m); № 1 and № 145, mapped in OpenStreetMap too, agree with it on 82 to 98% of their length. Many records were changed in November and December 2026, № 59 that started on 22 December is there.
- There is no timetable and no interval. The wait is an assumption (7 minutes) and it matters much: from the centre 188,000 residents are within 30 minutes with a wait of 7 minutes, 303,000 with 3 minutes.
- Night variants of № 3, 13, 16, 19, 35, 45 and 55 are left out. The source does not mark them; they were told apart by the numbers of their records.
- Suburban lines are cut at the edge of the map.

Looked at and not used: 2GIS (the terms of its directory API forbid saving the data; those of its transport API were not read), Wikiroutes (closed to programs like this one), OpenStreetMap (33 lines, most of them old). No GTFS of Bishkek was found.

## Outside map backgrounds

Off by default. If a person chooses them, their browser loads pictures from `tiles.openfreemap.org` or `tile.openstreetmap.org`, which then see the address of the visitor and the viewed place. The interface says so at the choice.

## Obligations

Reports and the map name the source. If you publish an adapted database made from OpenStreetMap data, ODbL asks you to share it under the same licence.
