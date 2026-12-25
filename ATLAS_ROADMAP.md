# Roadmap

## Done: first version
The way from registration to a finished report works, see [ATLAS_PROGRESS.md](ATLAS_PROGRESS.md).

## Next: a pilot with real people
1. Build and start the containers, deploy to a test server with HTTPS (needs the decision of the owner: it costs money and becomes public).
2. Check with a live Claude key: quality of answers, cost, refusals.
3. Email for invitations and password reset (needs a mail service). Two-factor sign-in.
4. Test with several people at once and with a whole city instead of its centre.
5. Tile cache on the server, simplified geometry for small zooms.

## Then: more precise answers
- Population data with a clear licence, so that access is counted for people and not for buildings.
- Entrances of buildings, slopes and crossings in the walking model.
- Public transport timetables (GTFS).
- Elevation and shade, noise from open data.

## Later
- Raster layers and satellite images.
- Joint editing of a scenario in real time.
- Standard formats of city models (CityGML, 3D Tiles).
- Single sign-on for large organizations.

## Not planned, on purpose
Control of real infrastructure, following of people or vehicles, profiles of residents, public maps of weak points of critical infrastructure.
