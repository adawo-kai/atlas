# Deployment

Nothing has been deployed. The container files are written and `docker compose config` accepts them, but the images were **not built or started**: the computer they were written on had no room for them. Expect to fix small things on the first build.

## With Docker

1. Copy `.env.example` to `.env`. Replace both `CHANGE_ME` values with long random strings (letters and digits, they are part of an address). Add two keys, each made with
   `python -c "import base64, secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"`:
   `ATLAS_SECRET_KEYS` closes the secrets of two-step sign-in, `ATLAS_BACKUP_KEY` closes the archives. Keep a copy of both outside the server.
2. `docker compose up --build`
3. Open http://127.0.0.1:3010

Containers: `db` (PostGIS), `migrate` (runs once), `api`, `worker`, `worker-2` (a second pair of hands that makes no archives), `web`. Only `web` is published, and only on the local address.

## On the internet, the short way

`deploy/https.yml` adds Caddy, which gets the HTTPS certificate by itself, and turns on the production settings. On a rented server with Docker, once the name of the site points to it:

1. Copy the project there. Run `python3 scripts/dev.py setup` on your own computer or make the values by hand: `.env` needs `ATLAS_DB_APP_PASSWORD`, `ATLAS_DB_ADMIN_PASSWORD`, `ATLAS_SECRET_KEYS`, `ATLAS_BACKUP_KEY` and `ATLAS_DOMAIN=your.name`. Use new passwords and keys, not those of the home computer, unless its archive is restored there.
2. `docker compose -f docker-compose.yml -f deploy/https.yml up --build -d`
3. Open the site, register the owner, then set `ATLAS_ALLOW_REGISTRATION=false` in `.env` and repeat the command.

The composition was checked with `docker compose config`. It was not started on a server, because that needs a paid server and a name.

## On the internet, in detail

1. A server with 4 GB of memory is a reasonable start for one city district. For a whole city like Bishkek with two workers 8 GB is a careful guess, not a measurement.
2. An HTTPS proxy (Caddy, nginx) in front of `web`. Put the address from which the proxy reaches `web` into `ATLAS_WEB_TRUSTED_PROXIES` (with Docker it is usually the gateway, 10.77.0.1). Without it all visitors count as one address and share the limits on sign-in attempts. Never put an address there that visitors can use directly.
3. In `.env`: `ATLAS_ENV=production` and `ATLAS_COOKIE_SECURE=true`. The API refuses to start in production without the second one and without `ATLAS_SECRET_KEYS`. The API description is switched off in production.
4. `ATLAS_ALLOW_REGISTRATION=false` once the owner has an account, if people should join only by invitation.
5. Never publish the ports of the database or of the API.
6. Backups. The worker makes an encrypted archive of the database and the files every day, restores it into a separate database to check it, and tells the owners when that fails. In the containers the archives lie in the volume `backups`, on the same server. Copy them to another machine every day, for example `docker compose cp worker:/app/backups ./backups` and then your usual way of copying. Keep `ATLAS_BACKUP_KEY` and `ATLAS_SECRET_KEYS` somewhere else: without them an archive cannot be opened, with them anyone can read it. Try a restore before you need one ([restore.ru.md](restore.ru.md), in Russian). The part for containers was not tried.
7. Watch `/readyz` of the API (it checks the database), and the free space of the disk.

ATLAS sends no email. Invitations are links that you pass on yourself, and a forgotten password is replaced on the server with `python -m atlas.admin reset-password`. For a lost phone there is `reset-two-step`: make sure first that the person is who they say.

## Updating

Make a backup, get the new code, `docker compose up --build -d`. Migrations run in `migrate` before the API starts.
