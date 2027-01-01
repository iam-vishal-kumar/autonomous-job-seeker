# Deployment

## Try it with Docker

Install Docker Desktop (Windows, Mac) or Docker Engine with the Compose plugin (Linux).

1. Create the settings file. Without Python, copy `.env.example` to `.env` and replace each `change-me` value.

```powershell
uv run --project backend python backend/scripts/generate_env.py
```

2. Start everything.

```powershell
docker compose up -d --build
```

3. Open http://localhost. If port 80 is taken, set `HTTP_PORT=8080` and `SITE_URL=http://localhost:8080` in `.env`.

| Service | Purpose |
| --- | --- |
| `nginx` | The only published port. Sends `/api` to `backend`, `/mcp` to `mcp`, the rest to `frontend` |
| `frontend` | Next.js |
| `backend` | API |
| `mcp` | The seven MCP servers |
| `worker` | Celery worker. `WORKER_CONCURRENCY` sets how many tasks run at once |
| `scheduler` | Celery beat. Run exactly one |
| `migrate` | Updates the database at each start, then exits |
| `postgres`, `redis` | Data and queue, reachable only inside the Docker network |

## A server with HTTPS

You need a Linux server (2 CPUs and 4 GB of memory are a sensible start), a domain that points to it, and ports 80 and 443 open.

1. Clone the repository to `/opt/careersync` and create `.env` as above. Then set:

```ini
ENVIRONMENT=production
COOKIE_SECURE=true
SITE_URL=https://jobs.example.com
DOMAIN=jobs.example.com
# openssl rand -hex 24   (letters and digits only, it becomes part of an address)
POSTGRES_PASSWORD=
```

Set the password before the first start: PostgreSQL keeps the one it was created with.

2. Get the first certificate while port 80 is free:

```bash
docker compose -f docker-compose.yml -f docker-compose.https.yml run --rm -p 80:80 --entrypoint certbot certbot certonly --standalone -d jobs.example.com --agree-tos -m you@example.com
```

3. Start. Certificates renew by themselves from then on.

```bash
docker compose -f docker-compose.yml -f docker-compose.https.yml up -d --build
```

Adding `COMPOSE_FILE=docker-compose.yml:docker-compose.https.yml` to `.env` saves typing both files every time.

4. Create the administrator:

```bash
docker compose exec backend python -m app.cli create-admin you@example.com "Your Name"
```

## Updates and migrations

Make a backup, then:

```bash
git pull && docker compose up -d --build
```

The `migrate` service runs `python -m app.cli migrate` before anything else starts. Alembic migrations only move forward here; to go back, restore the backup with the older version of the code.

## Backups

```bash
sh infra/backup.sh
```

It saves the database and the uploaded files to `backups/` and keeps the last 14. Run it daily with cron, copy the files to another machine, and keep a copy of `.env`: without `ENCRYPTION_KEY`, connected accounts cannot be read. The backups contain personal data.

Restore (this **replaces** the current data):

```bash
docker compose stop backend worker scheduler mcp
docker compose exec -T postgres sh -c 'pg_restore --clean --if-exists -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < backups/db-DATE.dump
docker compose start backend worker scheduler mcp
docker compose exec -T backend tar -C /srv/var/uploads -xf - < backups/uploads-DATE.tar
```

Try a restore before you need one.

## Monitoring

- `/api/health`: the API process answers. `/api/ready`: it reaches the database and Redis. Point an uptime monitor at `/api/ready`.
- `docker compose ps` shows the health of each service.
- `docker compose logs -f backend worker` shows logs as JSON with a request id. Files rotate at 5 × 10 MB per service.
- **Profile & Settings → Administration** lists background tasks that failed for good.

## Frontend on Vercel, everything else on a server

1. Deploy the server as above, for example at `https://api.example.com`.
2. In Vercel, import the repository with `frontend` as the root directory and set `API_INTERNAL_URL=https://api.example.com`. It is read at build time.
3. In the server's `.env`, set `SITE_URL` to the Vercel address. In this setup it is no longer the server's own address, so MCP clients must replace the host in the address that the app shows them.

The browser still only talks to the Vercel address, so cookies work unchanged. The API then sees Vercel's address instead of each visitor's, which means that the sign-in limit is shared: raise `AUTH_RATE_LIMIT_PER_MINUTE`. Vercel's own limits on request time can cut off long actions. The single-server setup has neither problem.

## Credentials

| Feature | Settings | Where to get them |
| --- | --- | --- |
| Gemini | `GEMINI_API_KEY` | https://aistudio.google.com/apikey |
| Gmail, Google Calendar | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google Cloud Console, OAuth client of type *Web application*, with the Gmail and Calendar APIs enabled |
| Outlook, Microsoft Calendar | `MICROSOFT_CLIENT_ID`, `MICROSOFT_CLIENT_SECRET` | Microsoft Entra admin center, app registration |
| Adzuna jobs | `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | https://developer.adzuna.com/ |
| USAJOBS | `USAJOBS_EMAIL`, `USAJOBS_API_KEY` | https://developer.usajobs.gov/ |
| Direct submission | `GREENHOUSE_SUBMIT_KEYS` | The employer that owns the Greenhouse board |

Register these redirect addresses with Google and Microsoft: `<SITE_URL>/api/v1/integrations/google/callback` and `<SITE_URL>/api/v1/integrations/microsoft/callback`. Google reviews apps that read Gmail before people outside your test users can connect. Restart the containers after changing `.env`.

If other people will use your site, use a Gemini key with billing turned on. Google asks developers not to send personal information to the free service, and requires the paid one for users in the European Economic Area, Switzerland and the United Kingdom. See the [Gemini API terms](https://aistudio.google.com/docs/terms).
