![ATLAS](docs/img/cover.webp)

# ATLAS

Urban intelligence and digital twin platform. ATLAS brings the map, the data, the calculations, the what-if scenarios and the reports of a city into one place, and shows for every figure which data and which method it comes from.

[![CI](https://github.com/adawo-kai/atlas/actions/workflows/ci.yml/badge.svg)](https://github.com/adawo-kai/atlas/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.13-1F6B7A) ![FastAPI](https://img.shields.io/badge/FastAPI-1F6B7A) ![PostGIS](https://img.shields.io/badge/PostgreSQL_17-PostGIS-1F6B7A) ![Next.js](https://img.shields.io/badge/Next.js-MapLibre-1F6B7A)

**По-русски.** ATLAS это цифровая копия города. На карте видно каждое здание, парк и улицу. Можно спросить, где не хватает парков и как далеко идти до школы, нарисовать новый парк и увидеть, что изменится, а потом скачать отчёт. Демо показывает центр Бишкека на открытых данных. [Как запустить](docs/launch.ru.md)

## See it

| Explore the city | Test an idea |
| --- | --- |
| ![City Explorer](web/public/shots/en-explorer.webp) | ![Scenario Lab](web/public/shots/en-scenario.webp) |
| Every object opens with its source, licence and date. | Add a park on a copy of the city and compare it with today by the same code. |

| Ask in plain words | Take the result away |
| --- | --- |
| ![AI Copilot](web/public/shots/en-copilot.webp) | ![Report](web/public/shots/en-report.webp) |
| The assistant answers only from calculations and links to them. | Thirteen kinds of reports in PDF, HTML, CSV and GeoJSON. |

## What it does

| Part | What you get |
| --- | --- |
| Start screen | What is far from home, in plain words, with a map for each kind of service |
| City Explorer | Vector map with layers, filters, 3D, search, measuring, drawing, saved views |
| Data Center | Import of GeoJSON, CSV, KML, Shapefile and GeoPackage; every rejected or repaired record is listed; versions, source, licence, date |
| Data quality | 22 checks of every dataset, corrections as new versions that can be taken back |
| Analytics | 20 calculations: walking access, green space, building density, underserved places, where to build a park, a school or a clinic |
| Scenario Lab | Add, change and remove objects on a copy of the city, undo, history, comparison |
| AI Copilot | Works without any AI service; Claude can be connected. A number that no calculation produced never reaches the answer |
| Teams | Organizations, six roles, invitations, comments, audit log, two-step sign-in |

ATLAS is a planning tool. A scenario shows a **modeled result under the selected assumptions**, not a forecast. ATLAS does not follow people, does not build profiles of residents and does not control infrastructure.

## How it is built

```mermaid
flowchart LR
  B[Browser<br>Next.js, MapLibre] -->|/api/v1| A[FastAPI]
  A --> D[(PostgreSQL<br>PostGIS)]
  W[Worker<br>calculations, reports, backups] --> D
  A -. optional .-> C[Claude]
```

Three ideas carry the rest:

- **A dataset never changes, it gets a new version.** A result can be repeated later with exactly the data it was made from.
- **Calculations do not know whether a scenario is on.** They read one "effective state" of the city, so the present and the plan are always compared by the same code.
- **No figure without a run.** Every number in a report or an answer leads to a stored calculation with its parameters, method version and sources.

More in [Architecture](docs/architecture.md) and [Decisions](docs/decisions.md).

## Run it

You need Python 3.13 with [uv](https://docs.astral.sh/uv/), Node.js 24, and PostgreSQL 17 with PostGIS 3. On Windows put the PostgreSQL binaries (the EDB zip archive and the PostGIS bundle) into `.local/pgsql`.

```bash
git clone https://github.com/adawo-kai/atlas && cd atlas
cd backend && uv sync && cd ..
cd web && npm ci && cd ..
python scripts/dev.py setup        # random passwords and keys go to .env
python scripts/dev.py start        # database, API, worker, web app
python scripts/dev.py seed         # demonstration city; sign-in details go to .local/demo-login.txt
```

Open http://127.0.0.1:3010. The description of the API is at http://127.0.0.1:8010/api/docs. Docker files are in the repository, see [Deployment](docs/deployment.md).

To connect Claude, set `ATLAS_AI_PROVIDER=anthropic` and `ATLAS_ANTHROPIC_API_KEY` in `.env`. Questions, names of districts and results of calculations are then sent to Anthropic; files are not. The interface says which mode is on.

## Tests

```bash
python scripts/dev.py test -n 4                                # backend, on a separate database
cd web && npm run typecheck && npm run lint && npm test
cd web && npm run e2e                                          # browser, needs the running application
```

What was run, what was measured and what a security review found is written down in [Test status](docs/test-status.md).

## Before you rely on it

This is a working first version. It has not been deployed to the internet, tested under load by many users or checked by an independent security firm. Read [Known limitations](docs/known-limitations.md).

## Documents

[Architecture](docs/architecture.md) · [Decisions](docs/decisions.md) · [Data sources](docs/data-sources.md) · [Test status](docs/test-status.md) · [Known limitations](docs/known-limitations.md) · [Roadmap](docs/roadmap.md) · [Deployment](docs/deployment.md) · [Restore from a backup](docs/restore.ru.md) (Russian)

Made by [Ilim Alisherov](https://github.com/adawo-kai) with Claude Code. Map data © OpenStreetMap contributors, [ODbL](https://www.openstreetmap.org/copyright). Typeface IBM Plex, SIL Open Font License.
