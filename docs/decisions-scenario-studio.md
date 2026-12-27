# Decisions: scenario studio and data quality

Decisions of the first version are in [docs/decisions.md](decisions.md) and still hold.

| Decision | Why | Price |
| --- | --- | --- |
| A scenario draft has a revision number; every write says which one it saw | Two people cannot replace each other's work without a word | The second person has to look and confirm |
| Undo and redo work through a stored history, not in the browser | They survive a reload and work for a team | One more table |
| Secrets of two-step sign-in are encrypted with a key from `.env`, several keys are allowed | A copy of the database alone does not open accounts; keys can be changed without a pause | Who loses the key has to reset two-step sign-in. The old key is kept as long as the archives made with it |
| An archive is one encrypted file with the database and the uploaded files; it is restored into a separate database after it is made | A backup that was never restored is only a hope | Twice the work once a day |
| The second place for archives is empty by default | Only the owner knows which disk is outside this computer | Until it is set, one broken disk takes the data and the archives |
| A restore never deletes: the present data is renamed and kept | A wrong archive can be undone | Space on disk |
| A check of data only reads. A correction is a new version of the dataset | The present version stays and can be returned to | More space |
| New data is checked without being asked; 30 reports a dataset and 1000 objects a rule are kept, counts are always exact | The list stays short, the table does not grow without end | Older details are gone |
| A place is "underserved" by the number of services out of reach, which the person chooses | There is no norm in the data, so ATLAS does not pretend to know one | It is an assumption and is shown as one |
| Results and quality reports keep codes and numbers, words are added when shown | Both languages, and wording can be improved later | Every code needs a text, a test checks it |
| Charts are bars from zero, drawn from the tables of the result | They cannot show anything that the table does not | No other kinds of charts |
| A comparison calculates once what the scenario does not touch | A minute became 36 seconds in a city of 200,000 buildings | Every calculation must name the categories that it reads; a test compares with the full calculation |
| The assistant offers only questions that it can answer | No dead ends | The list is fixed |
| New code is tried in a separate copy (own database, files, ports) before the working program is updated | The data of the owner is not a test object | About a minute more |
| Old archives are removed only after a newer one was restored for a trial | A fault of the check cannot cost the last good archive | While checks fail, archives take more space |
| A draft follows an object into the corrected version of its dataset; a saved version stays with its data | Work is not lost, and saved results do not change | After an import of other data a change still loses its object, and the scenario says so |

Not done on purpose, because it needs the owner: pushing to GitHub, a server, a connected AI model, anything paid or public.
