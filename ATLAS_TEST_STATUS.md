# Test status

Last full run: 26 December 2026, on the development computer (Windows 11, Chrome).

| Check | Result |
| --- | --- |
| Backend tests (`pytest`, real PostGIS, separate database) | 163 passed, 0 failed, 16 s |
| Web unit tests (`vitest`) | 18 passed |
| Browser tests (`playwright`, whole way from registration to history) | 14 passed, 1.3 min |
| `ruff`, `eslint`, `tsc`, production build | clean |
| `npm audit` of production packages | 0 known vulnerabilities |
| Every page at 1440 and 390 px: console errors, sideways scrolling | none found. English: 21 pages, before the last small fixes. Russian: 20 pages (a report was not open), 8 of them again on the final build |
| Stop and start of everything: same data | yes |
| Backup restored into a separate database | row counts equal |
| `docker compose config` | accepted |

**Not run:** container builds, CI, a live request to Claude, load with many users, other browsers, an outside penetration test, a check of Python packages against a vulnerability database.

## The twelve browser steps

Registration and organization; demonstration city; sign-out and sign-in; map, layers, search, object and source; upload of GeoJSON with a broken record; building density; green space; walking access; scenario drawn, saved and compared; question answered from calculations; report in four formats; history. Plus: isolation from another organization, both languages, work on a phone.

## Speed, one person, demonstration city (14,222 buildings)

| Action | Time |
| --- | --- |
| Overview | 59 ms median |
| Search by name | 24 ms |
| 24 map tiles of one screen | 0.2 s |
| Heaviest tile (buildings, zoom 13, 395 KB) | 277 ms |
| Analyses, with the queue | 0.4 to 3.7 s |
| City report, 9 pages | 8.4 s, PDF export 0.9 s |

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
