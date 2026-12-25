# Decisions

| Decision | Why | Price |
| --- | --- | --- |
| One API, one worker, one PostgreSQL | One person can run and understand it | Very large cities will need more |
| Queue in PostgreSQL instead of Redis | One thing less to run; a job and its result are saved in one transaction | Hundreds of jobs a second are out of reach, and not needed |
| Synchronous SQLAlchemy | Calculations are blocking anyway; simpler code | Concurrency is limited by threads |
| Measure in UTM, store in WGS 84 | Correct areas and lengths, easy exchange | A city on the border of two zones uses one of them |
| Own vector tiles from PostGIS | Access rules hold for tiles too, no extra service | Tiles are not cached on the server |
| Every upload is a version | History, comparison, repeatable results | More space on disk |
| A scenario pins data versions when saved | The same result tomorrow | A draft moves together with the data |
| The same set of services in every calculation by default (schools, healthcare, parks, stops) | Figures of different screens can be compared | Other services are chosen by hand |
| AI chooses tools and does not calculate | Figures cannot be invented | It answers fewer kinds of questions |
| Works without AI | No cost, nothing leaves the server | Rules understand a limited set of questions |
| No email | No outside service was allowed | Invitations are links, passwords are reset on the server |
| Portable PostgreSQL, Docker not started | No space on drive C | Containers are untested |
| English and Russian from the start, one file of strings | A test checks that nothing is missing | |
| No figures without data: "no data" instead of 0 | A zero would be a false statement | More empty states to design |
| New accounts: 10 an hour from one address, a setting | Protection from mass registration | A large office behind one address may need more |
