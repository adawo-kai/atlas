# Tests and measurements: scenario studio and data quality

26 December 2026, on the development computer (Windows 11, Chrome). Figures of the first version are in [docs/test-status.md](test-status.md).

## Results

| Check | Before | Now |
| --- | --- | --- |
| Backend (`pytest`, real PostGIS) | 169 passed | 281 passed |
| Web unit tests (`vitest`) | 18 passed | 18 passed |
| Browser (`playwright`, on a separate copy of the program) | 16 passed | 24 passed, about 3 min |
| `ruff`, `eslint`, `tsc`, production build | clean | clean |

No existing test was removed.

## The mission in one sitting

`web/e2e/mission.spec.ts` goes through the fourteen steps of the task as one person: sign in, open the workspace, open the studio, make a scenario, add an object, change it, save a version, make a second scenario, compare both, order the layers, change a layer, run an analysis, open the data quality centre, make a report.

## What new tests cover

- Two people in one scenario; a refused write leaves everything as it was.
- Every address of the API against a stranger and against every role.
- Archives: made, opened, restored, compared; damaged, foreign and missing ones; a second place that is gone; failure reaches the owners.
- 22 rules of data quality on data that was spoiled on purpose, with counts worked out by hand; corrections and the way back.
- District profile, underserved places, straight line against real walk and two scenarios on a city whose figures are known.
- Reports in both languages: every word is translated, wide tables fit the page, charts are drawn from the tables.
- The quick comparison of scenarios gives exactly the result of the full one, for 12 categories of objects.
- Every question that the assistant offers is understood.

## Speed, invented city of 25 by 25 km, 200,000 buildings

`scripts/big_city.py`, one person, regular blocks, so a real city can be slower.

| Action | Before the mission | Now |
| --- | --- | --- |
| Building density, whole city | 9.8 s | 9.8 s |
| Walking access, whole city | 20.1 s | 19.9 s |
| A park is added and compared with the present state | 60.2 s | 35.6 s |
| District profile (25 districts) | new | 13.4 s |
| Underserved places | new | 4.3 s |
| Straight line against real walk | new | 4.0 s |
| Check of data quality (287,325 objects) | new | 13.6 s |
| Building tile, zoom 12, first time and again | 0.4 s, 11 ms | 0.4 s, 10 ms |

The 60.2 s were measured with the code of this mission before the last change. "New" calculations use a street network that was already built.

Forty requests at once of one person: 20.4 s with 78 refusals before, 0.74 s without refusals now.

## A real large city: all of Bishkek

150,670 buildings, 27,435 streets and paths, on the same computer. Loading takes 70 s, both dates included.

| Action | Time |
| --- | --- |
| Overview of the city | 18 s |
| Building density | 7.6 s |
| Walking access | 9.5 s |
| District profile | 9.4 s |
| Underserved places | 4.7 s |
| Straight line against real walk | 6.8 s |
| Buildings of 2021 and 2026 compared | 6.1 s, was 51 s |
| Check of the data quality of buildings | 28 s, before did not finish in 120 s |

The two slow places were found only with real data and were fixed; the figures of the comparison stayed the same.

## Review at the end

A second AI reviewer, who had not written the code, read everything that this mission added. It found no critical problem, 2 serious, 7 medium and 3 small ones. All twelve were fixed (migration 0005). Ten have tests of their own; the limit on repeated corrections and the container setting for the second place of archives were checked more lightly (the first by a refusal test of the same correction, the second by `docker compose config`).

| Found | Now |
| --- | --- |
| Undo and redo could put two changes of one object into a draft, so it was counted twice | Refused, and the database allows only one |
| After a change of the key of two-step sign-in an older archive could not be restored | The data comes back, with a remark which key is missing |
| Redo brought back a step that had been discarded | A new step closes the way to discarded ones for good |
| After a correction of data a changed object in a draft was counted twice | Drafts move to the same objects of the new version, and back |
| A street drawn at the wrong moment could stay in the shared street network | The shared network never reads a scenario |
| Old archives were removed before the new one was checked | They go only after a successful trial restore |
| Some failures of a check were not reported; a check that was cut off was not repeated | Both are |
| An open copy of the database could stay after a sudden stop, or land on a USB stick during a restore | Leftovers are removed; a restore unpacks on the disk of the program |
| Corrections could be repeated without limit; a question about data could hold the server | Limits; large checks go to the worker |
| Drawing an object deleted the earlier checks of drawn data | They stay |
| A comparison of two scenarios did not name the troubles and sources of the second | It does |
| Foreign requests could push sign-ins out of the record | They have a small budget of their own |

An older fault next to these was fixed too: a saved scenario lost its hand-drawn object after the next drawing.

## 27 December 2026

| Found | Now |
| --- | --- |
| The API closed quiet connections after 5 seconds, sometimes just as the web server sent the next request: error 500 | It keeps them for 75 seconds |
| Rivers and canals drawn as lines were filled on the maps of reports and made large blue shapes | They are lines |
| A number above a million in a limitation became `1.43934e+06` | Whole number |
| Opening the report of a whole city took 8 to 10 seconds, because every map drew all streets again | About 2 seconds |
| The map of a result showed the whole city, a walk of ten minutes was a dot | The map opens on the result |

The search for places was compared with a full search over all places, and a found place was put into a scenario: the comparison gave the promised number of residents.

## Not checked

Containers were never built. CI runs the backend tests, the web tests and the web build on every push. No request was made to a real AI model. Only Chrome. No outside penetration test. Many people at once for a long time.
