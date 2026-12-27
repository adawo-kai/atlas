# Known limitations

Read this before relying on a result or opening ATLAS to other people.

## Not verified

- **Containers.** Dockerfiles and `docker-compose.yml` are written, the compose file passes `docker compose config`. No image was built or started.
- **Claude as the language model.** The code follows the documentation and is tested with a stand-in. No real request was made, because no key was available. Quality and cost of answers are unknown.
- **Load.** Measured by one person on one computer. Many people at once, a city of a million objects and long operation were not tested.
- **Browsers.** Tested in Chrome only.
- **Security.** Reviewed by an AI reviewer, its seven findings were fixed, see [docs/test-status.md](test-status.md); the scenario studio was reviewed again, twelve findings were fixed, see [docs/test-status-scenario-studio.md](test-status-scenario-studio.md). There was no independent professional penetration test.

## Data

- OpenStreetMap shows what volunteers have drawn. A missing school in ATLAS may stand in the real city.
- Residents are counted only where a grid of population was added; the demonstration city has none and is counted in buildings.
- The difference between two dates mixes construction with better mapping.
- Not all names in the demonstration are translated.

## Calculations

- Streets are joined only where they share a vertex. A gap in the drawing is a gap in the network; "Network check" shows how much is connected.
- One walking speed. No slopes, stairs, traffic lights, fences or opening hours.
- Walking starts at the nearest point of the street, not at the entrance of the building.
- Objects outside the edge of the data are not known, so access near the edge is underestimated.
- Suggested findings and reports always use metric units.
- A scenario is a comparison under assumptions. It does not predict traffic, prices, demand or behaviour, and does not check ownership, rules or cost.

- Residents are an estimate (see `docs/data-sources.md`). New housing in a scenario does not add people. The demonstration city has no grid of residents and is still counted in buildings.
- "Where to build" knows only what is mapped. Free land is often a yard, and nothing is known about its owner, slope, pipes or plans. Every place has to be checked on the spot. Substations, yards, car parks and building sites are often not on the map. A person can turn down a place (`avoid`) or give a list of plots (up to 60).
- The load of schools rests on a list without a date and says nothing about shifts.

## Product

- No email: invitations are links, a forgotten password is replaced on the server.
- Two-step sign-in is a choice of each person, an organization cannot require it. The secret of the authenticator app is encrypted with a key from `.env`: who has both the database and the key can make codes (the password is still needed). No passkeys, no single sign-on.
- Every object drawn by hand makes a new version of its dataset. Hundreds of such edits will take space.
- Two people do not see each other's edits live. Scenarios, layers, names, descriptions and settings are protected: the second person is told what the first one wrote before it can be replaced. Saved views are not: there the later save wins.
- Without a connected model the assistant understands a limited set of questions and says so when it does not.
- No raster layers, no satellite images, no public transport timetables. Travel by bus is an estimate: one average speed, the same wait at every boarding (changes included), no intervals, so rare lines look better and streets with many lines worse than they are, no traffic jams.
- Interface languages: English and Russian.
- A visitor who is not signed in causes one `401` line in the browser console on the front page. This is expected.

## Operation

- The worker makes an encrypted archive of the database and the files once a day while the program runs, restores it into a separate database and compares it. Archives lie on the same disk as the data until `ATLAS_BACKUP_COPY_DIR` names another one. Without the key from `.env` they cannot be opened.
- The check of an archive compares the number of rows of every table and the checksum of every file, not every value in the tables.
- Two workers take jobs. Two large jobs at once still delay the third. The report about a whole city takes about two minutes.
- An upload stays in `storage/` until it is processed, a failed one for some days. ATLAS does not encrypt files or the database: use disk encryption.
- A GeoPackage with curved geometry or with layers made as SQL views is not read; views are refused on purpose, for security.
