# Decisions

| Decision | Why | Price |
| --- | --- | --- |
| One API, one worker, one PostgreSQL | One person can run and understand it | Very large cities will need more |
| Queue in PostgreSQL instead of Redis | One thing less to run; a job and its result are saved in one transaction | Hundreds of jobs a second are out of reach, and not needed |
| Synchronous SQLAlchemy | Calculations are blocking anyway; simpler code | Concurrency is limited by threads |
| Measure in UTM, store in WGS 84 | Correct areas and lengths, easy exchange | A city on the border of two zones uses one of them |
| Own vector tiles from PostGIS | Access rules hold for tiles too, no extra service | Tiles that are slow to draw are kept in the database for 30 days, compressed |
| Every upload is a version | History, comparison, repeatable results | More space on disk |
| A scenario pins data versions when saved | The same result tomorrow | A draft moves together with the data |
| The same set of services in every calculation by default (schools, healthcare, parks, stops) | Figures of different screens can be compared | Other services are chosen by hand |
| AI chooses tools and does not calculate | Figures cannot be invented | It answers fewer kinds of questions |
| Works without AI | No cost, nothing leaves the server | Rules understand a limited set of questions |
| GeoPackage is read with the SQLite of Python, not with GDAL | A crafted file could make GDAL read any file of the server | Curves and SQL views are not supported |
| Own small web server file around Next.js | `next start` passes on an invented visitor address, which defeats limits on sign-in attempts | One more file to keep up to date with Next.js |
| Codes from an app (TOTP) as the second step, not SMS or email | No outside service, no cost, works without a network | Who loses the phone and the recovery codes needs the administrator of the server: `reset-two-step` |
| A form sends the values it was opened with, the server refuses only if the same field changed | People who edit different fields do not disturb each other | Shapes and layers are not covered |
| From far away streets of one kind and name are drawn as one line | A tile of the whole city is 400 times smaller | Objects can be clicked only from zoom 13 |
| No email | No outside service was allowed | Invitations are links, passwords are reset on the server |
| Portable PostgreSQL, Docker not started | No space on drive C | Containers are untested |
| English and Russian from the start, one file of strings | A test checks that nothing is missing | |
| No figures without data: "no data" instead of 0 | A zero would be a false statement | More empty states to design |
| New accounts: 10 an hour from one address, a setting | Protection from mass registration | A large office behind one address may need more |
