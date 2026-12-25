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

## Outside map backgrounds

Off by default. If a person chooses them, their browser loads pictures from `tiles.openfreemap.org` or `tile.openstreetmap.org`, which then see the address of the visitor and the viewed place. The interface says so at the choice.

## Obligations

Reports and the map name the source. If you publish an adapted database made from OpenStreetMap data, ODbL asks you to share it under the same licence.
