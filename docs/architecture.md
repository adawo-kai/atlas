# Architecture

```
browser ── Next.js (3010) ── /api/v1 ──> FastAPI (8010) ──> PostgreSQL + PostGIS (5439)
                                                                 ▲
                                            worker: python -m atlas.jobs (queue in the same database)
                                            files: storage/ (uploads until they are processed), random names
```

The browser talks to one address. The web server (`web/server.mjs`, Next.js inside) passes `/api/v1` to the API, so the API needs no CORS and the session cookie is never readable by scripts.

## Backend, `backend/atlas`

| Module | Task |
| --- | --- |
| `main.py` | Application, request guard, security headers, one shape of errors |
| `access.py` | Who is asking, which organization and city, which role. All routes of a city start here |
| `api/` | Routes by subject: auth, organizations, data, maps, analysis, scenarios, reports, ai, collaboration |
| `geo/` | File reading (`importer`; only a Shapefile goes through GDAL, the reason is written there), validation and storing (`ingest`), coordinate systems (`crs`), the state of a city with or without a scenario (`effective`) |
| `analytics/` | 20 calculations. `people.py` spreads the grid of residents over dwellings, `sites.py` looks for places to build, `schools.py` compares pupils with places, `transit.py` adds lines to the street network. Each declares its parameters, metrics, tables, map, assumptions and limits. `network.py` is the pedestrian graph |
| `ai/` | `tools` (typed, limited to one city), `planner` (local rules), `provider` (Claude), `copilot`, `agents`, `narrate` (sentences from results) |
| `reports/` | Builds a report from stored runs; HTML with Jinja, PDF with Typst, maps in SVG |
| `jobs.py` | Queue on `FOR UPDATE SKIP LOCKED`, lease, retry, cleaning. A second worker (`ATLAS_WORKER_HELPER=true`) only takes jobs; archives and cleaning stay with the first |
| `demo/` | The demonstration city and its data |

## Main ideas of the data model

- **Dataset → version → feature.** An upload never overwrites: it makes a version. One version is active. Source, licence and date belong to the dataset and version.
- **Scenario → version → change.** A change adds, modifies or removes one object. Saving a version pins the versions of all datasets, so the result can be repeated later.
- **Effective state.** `geo/effective.py` builds temporary tables "present data plus changes of the scenario". Calculations read only these tables and do not know whether a scenario is on.
- **Analysis run.** Kind, parameters, method version, sources with their versions, result and time are stored. Reports and answers of the assistant refer to runs.

## Coordinates

Stored in EPSG:4326. Every city has a metric system (its UTM zone), used for areas, lengths, grids and distances. Vector tiles are made in EPSG:3857 only for drawing; slow ones are kept in `tile_cache` by version, category and place.

## Walking distance

Streets and paths are cut at shared vertices into a graph. Buildings and facilities are joined to the nearest edge within a limit. Shortest paths use Dijkstra from SciPy. Speed is one number (4.8 km/h by default). There are no slopes, traffic lights or waiting.

## AI

1. The question goes to the planner: built-in rules, or Claude if it is connected.
2. The planner may only call typed tools. The tools take the city from the session, never from the text.
3. Text from data (names, attributes) is marked as data for the model.
4. Every number of an answer is looked up in the results of the tools. If one is not found, the answer is replaced by sentences built directly from the results.
5. The answer keeps links to runs, sources and method versions.

## Security in short

Argon2id passwords; optional two-step sign-in (TOTP, each code works once, recovery codes stored as hashes); sessions stored as hashes; HttpOnly SameSite cookie; own header plus Origin check against cross-site requests; Content-Security-Policy with a nonce; limits on size of requests, files, unpacked files, records and vertices; time limits on calculations; rate limits in the database; roles checked on the server; audit log. The database role of the application owns its database and nothing else.
