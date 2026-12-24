# Deployment

The product runs on one server with Docker. `BASLAT-TAM.bat` and `docker compose up` are meant for one's own computer; the site then answers only there.

## On a server with a domain

Needs Linux, Docker, 16 GB of memory, 30 GB of disk, a domain that points to the server, and open ports 80 and 443. An NVIDIA card makes answers fast.

```sh
git clone <address of this repository> colophon && cd colophon
for n in DB_ADMIN DB_OWNER DB_API DB_WORKER; do echo "${n}_PASSWORD=$(openssl rand -hex 24)"; done > .env
echo "LLM_KEY=$(openssl rand -hex 24)" >> .env
echo "SECRETS_KEY=$(openssl rand -hex 32)" >> .env
echo "DOMAIN=docs.example.com" >> .env
docker compose --profile llm -f compose.yaml -f compose.production.yaml up --build --detach
```

`compose.production.yaml` adds Caddy, which gets a certificate by itself, and switches the API to production: HTTPS only, cookies bound to the host, no public API description. After the first account, set `SIGN_UP=false` in `.env` and start again: then people join by invitation only.

With an NVIDIA card add `-f compose.gpu.yaml` (needs the NVIDIA Container Toolkit).

> The file has been checked with `docker compose config`, and the API has been started with these settings. It has not run on a public server yet.

## Backup

Three things belong together: the database, the files and `.env`. Without `SECRETS_KEY` from `.env`, connected accounts have to be connected again.

```sh
docker compose exec -T db pg_dump -U postgres -Fc colophon > colophon.dump
docker compose cp api:/data/files ./files-backup
cp .env env-backup
```

On Windows use the command prompt, not PowerShell, because PowerShell changes the first file.

## Restore, on an empty installation

```sh
cp env-backup .env
docker compose up --detach db bootstrap
docker compose exec -T db psql -U postgres -c 'DROP DATABASE colophon WITH (FORCE)' -c 'CREATE DATABASE colophon'
docker compose exec -T db pg_restore -U postgres -d colophon --exit-on-error < colophon.dump
docker compose up --detach
docker compose cp ./files-backup/. api:/data/files
docker compose exec -u root api chown -R app /data/files
```

Dump and restore of the database are tested, access rules included. The other commands are not.

## Update

`git pull`, then start again. The database is updated by itself, and the update from 0.8.1 to the current version is tested with existing data. Make a backup first.

## Watch

- `/healthz` says that the process lives, `/readyz` that the database is usable.
- `/metrics` (Prometheus) exists once `COLOPHON_METRICS_TOKEN` is set.
- Settings, System shows administrators models, waiting work and work that was given up.
