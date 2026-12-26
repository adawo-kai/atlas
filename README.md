# ATLAS

Urban Intelligence & Digital Twin Platform. ATLAS brings the map, the data, the calculations, the what-if scenarios and the reports of a city into one place, and shows for every figure which data and which method it comes from.

![City Explorer](web/public/shots/en-explorer.webp)

Русская инструкция по запуску: [docs/launch.ru.md](docs/launch.ru.md)

## What works

| Part | What it does |
| --- | --- |
| Start screen | What is far from home, in plain words and in numbers of residents, with a map for each kind of service |
| City Explorer | Vector map with layers, order, opacity, filters, 3D, search, object details with their source, measuring, drawing, saved views |
| Data quality | 22 checks of every dataset, history, objects on the map, export, corrections as new versions that can be taken back |
| Data Center | Import of GeoJSON, CSV, KML, zipped Shapefile and GeoPackage; every rejected or repaired record is listed; versions, source, licence, date |
| Analytics | 20 calculations: where to build a park, a school or a clinic so that it helps the most residents, reach on foot and by bus, area overview, building density, land use, distribution, area comparison, green space, service coverage, walking access, catchment, route, network check, scenario comparison, two scenarios, district profile, underserved places, straight line against real walk, change over time |
| Scenario Lab | Add, change and remove objects on a copy of the city, undo and redo, history, status, save versions, compare with the present state or with another scenario by the same code |
| AI Copilot | Answers only from calculations, with links to them. Works without any AI service; Claude can be connected. Ten narrow agents compose a checked report |
| Reports | Thirteen kinds with charts, in PDF, HTML, CSV and GeoJSON, English and Russian |
| Teams | Organizations, six roles, invitations, restricted cities, comments, activity, audit log |

The demonstration city is the centre of Bishkek: real OpenStreetMap data for December 2026 and December 2020.

ATLAS is a planning tool. A scenario shows a **modeled result under the selected assumptions**, not a forecast. ATLAS does not follow people, does not build profiles of residents and does not control infrastructure.

Status: a working first version that runs on one computer. It has not been deployed to the internet or tested under load by many users. Read [ATLAS_KNOWN_LIMITATIONS.md](ATLAS_KNOWN_LIMITATIONS.md) before you rely on it.

## Run it

You need Python 3.13 with [uv](https://docs.astral.sh/uv/), Node.js 24, and PostgreSQL 17 with PostGIS 3.

**On this computer everything is already installed** (a portable PostgreSQL is in `.local/pgsql`):

```
python scripts/dev.py start        # database, API, worker, web app
python scripts/dev.py seed         # demonstration city; sign-in details go to .local/demo-login.txt
python scripts/dev.py status
python scripts/dev.py stop
```

Then open http://127.0.0.1:3010

**On another computer**

1. Put PostgreSQL 17 binaries with PostGIS into `.local/pgsql` (Windows: the EDB zip archive and the PostGIS bundle), or use Docker (`docker compose up --build`, see [docs/deployment.md](docs/deployment.md)).
2. `cd backend && uv sync`
3. `cd web && npm ci`
4. `python scripts/dev.py setup`, then `start` and `seed`

## Connect Claude (optional)

Without it the assistant recognises a fixed set of questions with built-in rules, and nothing leaves the server.

```
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

The ATLAS server itself reads its key from `.env`: `ATLAS_AI_PROVIDER=anthropic` and `ATLAS_ANTHROPIC_API_KEY`. The default model `claude-opus-5-6` needs 30-day data retention on the side of Anthropic. If the model declines a request, the server-side fallback of the API answers with another Claude model. Questions, names of districts and datasets, and results of calculations are sent; files are not. The interface says which mode is on.

## Tests

```
python scripts/dev.py test -n 4        # backend, on the separate database atlas_test
cd web && npm run typecheck && npm run lint && npm test
cd web && npm run e2e                  # browser, needs the running application
```

The browser tests register several people an hour from one address, so set `ATLAS_REGISTRATIONS_PER_HOUR=200` in `.env` on a development computer.

## Administration

```
cd backend && .venv/Scripts/python -m atlas.admin reset-password person@example.com
cd backend && .venv/Scripts/python -m atlas.admin reset-two-step person@example.com   # phone and recovery codes are lost
python scripts/dev.py backup           # encrypted archive of database and files in .local/backups; the worker also makes one a day
python scripts/dev.py export-key FILE  # keep this file outside the computer: without the key no archive can be opened
python scripts/dev.py check-backup     # restores the newest archive into a separate database and compares every table and file
python scripts/dev.py reset-demo --ru  # deletes and makes again only the demonstration organization (without --ru in English)
```

## Documents

[Architecture](ATLAS_ARCHITECTURE.md) · [Decisions](ATLAS_DECISIONS.md) · [Data sources](ATLAS_DATA_SOURCES.md) · [Test status](ATLAS_TEST_STATUS.md) · [Known limitations](ATLAS_KNOWN_LIMITATIONS.md) · [Progress](ATLAS_PROGRESS.md) · [Mission 02 and 03](ATLAS_MISSION_02_PROGRESS.md) · [Roadmap](ATLAS_ROADMAP.md) · [Repository audit](ATLAS_REPOSITORY_AUDIT.md) · [Next session](ATLAS_NEXT_SESSION.md) · [Deployment](docs/deployment.md)

API description on a development server: http://127.0.0.1:8010/api/docs

Map data © OpenStreetMap contributors, [ODbL](https://www.openstreetmap.org/copyright). Typeface IBM Plex, SIL Open Font License.
