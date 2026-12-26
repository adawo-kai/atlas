# Deployment

Nothing has been deployed. The container files are written and `docker compose config` accepts them, but the images were **not built or started**: the computer they were written on had no room for them. Expect to fix small things on the first build.

## With Docker

1. Copy `.env.example` to `.env`. Replace both `CHANGE_ME` values with long random strings (letters and digits, they are part of an address).
2. `docker compose up --build`
3. Open http://127.0.0.1:3010

Containers: `db` (PostGIS), `migrate` (runs once), `api`, `worker`, `web`. Only `web` is published, and only on the local address.

## On the internet

1. A server with 4 GB of memory is a reasonable start for one city of this size.
2. An HTTPS proxy (Caddy, nginx) in front of `web`. Put the address from which the proxy reaches `web` into `ATLAS_WEB_TRUSTED_PROXIES` (with Docker it is usually the gateway, 10.77.0.1). Without it all visitors count as one address and share the limits on sign-in attempts. Never put an address there that visitors can use directly.
3. In `.env`: `ATLAS_ENV=production` and `ATLAS_COOKIE_SECURE=true`. The API refuses to start in production without the second one. The API description is switched off in production.
4. `ATLAS_ALLOW_REGISTRATION=false` once the owner has an account, if people should join only by invitation.
5. Never publish the ports of the database or of the API.
6. A daily backup on another machine. Nothing in the containers does it. For example, in the crontab of the server:
   `15 3 * * * cd /srv/atlas && docker compose exec -T db pg_dump -U atlas_admin -Fc --exclude-table-data=tile_cache atlas > /backup/atlas-$(date +\%F).dump`
   and a copy of the `storage` volume. This line was not tried. Archives hold personal data and secrets of two-step sign-in: keep them encrypted. Try a restore before you need one (`scripts/dev.py check-backup` shows how, on a development computer).
7. Watch `/readyz` of the API (it checks the database), and the free space of the disk.

ATLAS sends no email. Invitations are links that you pass on yourself, and a forgotten password is replaced on the server with `python -m atlas.admin reset-password`. For a lost phone there is `reset-two-step`: make sure first that the person is who they say.

## Updating

Make a backup, get the new code, `docker compose up --build -d`. Migrations run in `migrate` before the API starts.
