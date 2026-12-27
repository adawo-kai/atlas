# Test status

State of the first version, 26 December 2026, midday, on the development computer (Windows 11, Chrome). **Newer results: [docs/test-status-scenario-studio.md](test-status-scenario-studio.md).**

| Check | Result |
| --- | --- |
| Backend tests (`pytest`, real PostGIS, separate database) | 169 passed, 0 failed, 16 to 25 s |
| Web unit tests (`vitest`) | 18 passed |
| Browser tests (`playwright`, whole way from registration to history) | 16 passed, 1.3 min |
| `ruff`, `eslint`, `tsc`, production build | clean |
| `npm audit` of production packages | 0 known vulnerabilities (first version; packages of the web app did not change since) |
| `pip-audit` of production packages | no known vulnerabilities |
| Every page at 1440 and 390 px: console errors, sideways scrolling | none found. English: 21 pages, before the last small fixes. Russian: 20 pages (a report was not open), 8 of them again on the final build |
| Stop and start of everything: same data | yes |
| `scripts/dev.py check-backup`: restored into a separate database | 29 tables, row counts equal |
| `docker compose config` | accepted |

**Not run:** container builds, CI, a live request to Claude, other browsers, an outside penetration test.

## The twelve browser steps

Registration and organization; demonstration city; sign-out and sign-in; map, layers, search, object and source; upload of GeoJSON with a broken record; building density; green space; walking access; scenario drawn, saved and compared; question answered from calculations; report in four formats; history. Plus: isolation from another organization, both languages, work on a phone, two-step sign-in with a code and with a recovery code, two people editing one field.

## Speed, one person, demonstration city (14,222 buildings)

| Action | Time |
| --- | --- |
| Overview | 47 ms median |
| Search by name | 16 ms |
| 24 map tiles of one screen, one after another | 0.4 s |
| Heaviest tile (buildings, zoom 13, 397 KB before compression), drawn before | 10 ms |
| Analyses, with the queue | 0.4 to 3.1 s |
| City report | 6.9 s, PDF export 1.0 s |

Nine clients at once (one account, on the same computer, three rounds of the overview and 24 tiles each, then a calculation): no errors, one screen of the map 1.5 s median and 1.7 s worst, a green space calculation 1.3 s median and 1.6 s worst.

## Speed, invented city of 25 by 25 km (200,000 buildings, 80,400 pieces of street)

Made by `scripts/big_city.py` in the test database. Regular blocks are simpler than a real city, so real data can be slower. Sizes are before compression.

| Action | Before | Now |
| --- | --- | --- |
| Street tile, zoom 10 | 4982 KB | 11 KB |
| Street tile, zoom 11 | 1784 KB | 6 KB |
| Building tile, zoom 12 | 1.3 s, 978 KB | 0.4 s the first time, then 11 ms, 336 KB |
| Building density, whole city | 40.7 s | 9.8 s |
| Walking access, whole city | 47.5 s | 20.1 s |
| Coverage by services, whole city | 7.0 s | 4.4 s |

The faster code was compared with the old one on the demonstration city: the same street network, the same built-up area, shares of cells equal to 3e-16, the same distances and counts.

## Security review, 26 December 2026

An AI reviewer attacked the running program and the import code. All findings are fixed, each has a regression test unless noted, and the main attacks were repeated against the running program.

| Severity | Finding | Fix |
| --- | --- | --- |
| Critical | A crafted GeoPackage made GDAL read other files of the server, secrets included | GeoPackage no longer goes to GDAL; views and virtual tables are refused |
| High | Limits on sign-in and registration could be avoided with an invented `X-Forwarded-For` | The web server writes the header from the real connection |
| High | A polygon with 200 tangled points occupied the worker for many seconds, a bigger one for minutes | Faster repair method, a limit on crossings, a time budget for each file |
| Medium | A person removed and invited again got an old role in a city back | City roles are deleted together with the membership |
| Medium | Many requests at once of one person stopped the API for 30 s | Separate connections for counters, at most 10 requests of one session run together |
| Low | A NUL character in a name gave error 500 | Answer 422 |
| Low | An email address and a password hash could get into the server log with an error | Values are hidden in database errors |

Found sound by the same review: isolation of organizations, sessions and cross-site protection, KML and ZIP import, SQL, XSS and content policy, PDF templates, tools of the assistant, database roles.

Accepted: the server reads the body of an upload (up to 60 MB) before it refuses a visitor who is not signed in.
