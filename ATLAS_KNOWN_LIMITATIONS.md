# Known limitations

Read this before relying on a result or opening ATLAS to other people.

## Not verified

- **Containers.** Dockerfiles and `docker-compose.yml` are written, the compose file passes `docker compose config`. No image was built or started.
- **Continuous integration.** `.github/workflows/ci.yml` has never run: nothing was pushed.
- **Claude as the language model.** The code follows the documentation and is tested with a stand-in. No real request was made, because no key was available. Quality and cost of answers are unknown.
- **Load.** Measured by one person on one computer. Many people at once, a city of a million objects and long operation were not tested.
- **Browsers.** Tested in Chrome only.
- **Security.** Reviewed by an AI reviewer, its seven findings were fixed, see [ATLAS_TEST_STATUS.md](ATLAS_TEST_STATUS.md). There was no independent professional penetration test.

## Data

- OpenStreetMap shows what volunteers have drawn. A missing school in ATLAS may stand in the real city.
- Access is counted for buildings, not for people: there is no population data.
- The difference between two dates mixes construction with better mapping.
- Not all names in the demonstration are translated.

## Calculations

- Streets are joined only where they share a vertex. A gap in the drawing is a gap in the network; "Network check" shows how much is connected.
- One walking speed. No slopes, stairs, traffic lights, fences or opening hours.
- Walking starts at the nearest point of the street, not at the entrance of the building.
- Objects outside the edge of the data are not known, so access near the edge is underestimated.
- Suggested findings and reports always use metric units.
- A scenario is a comparison under assumptions. It does not predict traffic, prices, demand or behaviour, and does not check ownership, rules or cost.

## Product

- No email: invitations are links, a forgotten password is replaced on the server.
- Two-step sign-in is a choice of each person, an organization cannot require it. The secret of the authenticator app is stored in the database as it is: who can read the database can make codes (the password is still needed). No passkeys, no single sign-on.
- Every object drawn by hand makes a new version of its dataset. Hundreds of such edits will take space.
- Two people do not see each other's edits live. Names, descriptions and settings are protected: the second person is told what the first one wrote before it can be replaced. The shape of an object in a scenario, the order and colours of layers and saved views are not: there the later save wins.
- Without a connected model the assistant understands a limited set of questions and says so when it does not.
- No raster layers, no satellite images, no public transport timetables.
- Interface languages: English and Russian.
- A visitor who is not signed in causes one `401` line in the browser console on the front page. This is expected.

## Operation

- `scripts/dev.py start` makes a backup when the last one is older than a day and keeps seven automatic ones. A computer that runs for weeks without a start gets no new ones, and a server needs its own schedule, see `docs/deployment.md`. The archives lie on the same disk and hold everything in the database, secrets of two-step sign-in included. Uploaded files are not in them.
- `scripts/dev.py check-backup` compares numbers of rows, not every value.
- One worker takes jobs in turn: a large import delays the jobs behind it. Start more workers to change that.
- An upload stays in `storage/` until it is processed, a failed one for some days. ATLAS does not encrypt files or the database: use disk encryption.
- A GeoPackage with curved geometry or with layers made as SQL views is not read; views are refused on purpose, for security.
