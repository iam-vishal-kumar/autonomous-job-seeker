# Testing

Run commands from the repository root. They work in PowerShell and CMD.

## Backend

The tests need PostgreSQL and Redis on this computer. Without your own, keep this running in a second window:

```powershell
uv run --project backend python backend/scripts/dev_services.py
```

```powershell
uv run --directory backend pytest -n 4 -m "not live"
```

They use separate databases named `careersync_test_*`, never your development data. Tests that call real job boards:

```powershell
uv run --directory backend pytest -m live
```

| File | Covers |
| --- | --- |
| `test_auth.py` | Sign-up, tokens, refresh rotation, roles, rate limits |
| `test_isolation.py` | One user trying to reach another's records |
| `test_profile_and_resumes.py` | Profile, uploads, versions, export |
| `test_jobs.py` | Providers, cleaning, duplicates, search, scoring |
| `test_applications.py` | Statuses, approvals, submission, reminders |
| `test_ai.py` | Gemini requests, which personal details are left out, the check against invented facts |
| `test_agents.py` | Every workflow, pause and resume, retries, limits |
| `test_mcp.py` | Every server over HTTP and stdio, scopes, audit |
| `test_workers.py` | Schedules, locks, duplicate tasks, dead letters |
| `test_integrations.py` | OAuth, Gmail, Microsoft, calendars |

Gemini, Greenhouse submission, Google and Microsoft are replaced by local stand-ins at the network level. These tests show that the app sends the right requests and handles the answers. They do not show that your credentials work.

## Frontend

```powershell
npm --prefix frontend run lint
```

```powershell
npm --prefix frontend run typecheck
```

```powershell
npm --prefix frontend test
```

## Browser

Start the app (`uv run --project backend python scripts/dev.py`), then use your installed Chrome. PowerShell:

```powershell
$env:E2E_CHANNEL="chrome"; npm --prefix frontend run test:e2e
```

CMD:

```bat
set "E2E_CHANNEL=chrome" && npm --prefix frontend run test:e2e
```

Each test signs up a new account and deletes it at the end. If you run them repeatedly, raise `AUTH_RATE_LIMIT_PER_MINUTE` in `.env`, because the default allows 10 sign-ups a minute. Pages are also checked with axe, except for colour contrast (see SECURITY.md, known limits).

## Continuous integration

`.github/workflows/ci.yml` runs all of this on GitHub with real PostgreSQL and Redis, then builds the containers and runs the browser tests through Nginx.
