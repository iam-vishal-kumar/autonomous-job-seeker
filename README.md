# CareerSync AI

CareerSync AI finds real job listings, scores them against your profile, prepares a resume and cover letter for each application, and tracks everything from saved to offer. Nine agents do the work. **Nothing is sent to anyone until you approve it.**

## What it does

- **Dashboard:** counts, charts, skill gaps, reminders and recent agent activity
- **AI Agent Center:** start workflows, follow each step, see every tool call, connect your own MCP client
- **Jobs & Opportunities:** listings from Greenhouse, Lever, Ashby, Remotive and Arbeitnow without any key, Adzuna and USAJOBS with one, and jobs you add yourself
- **Resume & Interview Studio:** upload, build, edit, compare versions, export to PDF and Word, cover letters, mock interviews
- **Applications & Automation:** board and table, approvals, recruitment email, schedules
- **Profile & Settings:** profile, preferences, integrations, account, administration

Without a Claude API key, everything still works except AI writing and analysis. Resumes are then built directly from your profile.

Most companies do not let other software submit applications. For those, CareerSync prepares everything, links to the official page, and you confirm once you have submitted. It submits by itself only to Greenhouse boards whose owner gave you a key.

## Architecture

```mermaid
flowchart LR
  Browser --> Web[Next.js]
  Web --> API[FastAPI]
  API --> DB[(PostgreSQL)]
  API --> Redis[(Redis)]
  Beat[Scheduler] --> Redis
  Redis --> Worker[Celery worker]
  Worker --> Graph[LangGraph agents]
  Graph --> MCP[7 MCP servers]
  Graph --> Claude[Claude API]
  Graph --> DB
  MCP --> DB
  MCP --> Boards[Job boards, Gmail, Microsoft]
  Client[Your own MCP client] --> MCP
```

| Folder | Contents |
| --- | --- |
| `backend/app` | API, services, agents, MCP servers, workers, providers |
| `backend/migrations`, `backend/tests` | Database migrations, tests |
| `frontend/src` | `app` (pages), `features` (the six modules), `components`, `lib` |
| `frontend/tests`, `frontend/e2e` | Component tests, browser tests |
| `infra`, `docker-compose*.yml` | Nginx, backups, containers |
| `scripts` | Development runner, reference documentation generator |

## Run it on your computer

You need [Python 3.12 or 3.13](https://www.python.org/downloads/), [uv](https://docs.astral.sh/uv/getting-started/installation/), [Node.js 22](https://nodejs.org/) and Git. Docker, PostgreSQL and Redis are **not** needed for development: the runner starts a bundled PostgreSQL and a small Redis stand-in.

Run these from the repository folder. They are the same in PowerShell, CMD and Linux or Mac shells.

1. Install the backend.

```powershell
uv sync --project backend
```

2. Create `.env` with random secrets.

```powershell
uv run --project backend python backend/scripts/generate_env.py
```

3. Install the frontend.

```powershell
npm --prefix frontend ci
```

4. Start everything, including database setup.

```powershell
uv run --project backend python scripts/dev.py
```

5. Open http://localhost:3000 and create an account. The API documentation is at http://localhost:8000/api/docs.

Ctrl+C stops everything. Your data stays in `.devdata`.

### Turn on Claude

Create a key at https://platform.claude.com/, put it in `.env` as `ANTHROPIC_API_KEY`, and restart. The default model is `claude-opus-5-6`; `ANTHROPIC_MODEL` and `ANTHROPIC_EFFORT` change model and depth. If Claude's safety filters decline a request, a fallback model answers it; `ANTHROPIC_ENABLE_FALLBACKS=false` turns that off. Email, calendar and further job sources: see [credentials](DEPLOYMENT.md#credentials).

### Start the parts one by one

With your own PostgreSQL and Redis, put their addresses in `.env`. Otherwise keep the first command running. Run each in its own window from the `backend` folder:

| Part | Command |
| --- | --- |
| PostgreSQL and Redis stand-in | `uv run python scripts/dev_services.py` |
| Create or update the database | `uv run python -m app.cli migrate` |
| API | `uv run uvicorn app.main:app --port 8000` |
| MCP servers | `uv run python -m app.mcp_servers --http` |
| Worker (Windows) | `uv run celery -A app.workers.celery_app worker --pool=threads --concurrency=4` |
| Worker (Linux, Mac) | `uv run celery -A app.workers.celery_app worker` |
| Scheduler | `uv run celery -A app.workers.celery_app beat` |
| Frontend (from `frontend`) | `npm run dev` |

Create an administrator:

```powershell
uv run --directory backend python -m app.cli create-admin you@example.com "Your Name"
```

## Run it with Docker

```powershell
docker compose up -d --build
```

This needs the `.env` from step 2 and opens at http://localhost. [DEPLOYMENT.md](DEPLOYMENT.md) covers HTTPS, backups, updates and Vercel.

## More

[Status and open points](DEVELOPMENT_STATUS.md) · [Agents](AGENT_ARCHITECTURE.md) · [MCP](MCP_SETUP.md) · [API](API_DOCUMENTATION.md) · [Database](DATABASE_SCHEMA.md) · [Security](SECURITY.md) · [Testing](TESTING.md) · [Deployment](DEPLOYMENT.md) · [Audit](PROJECT_AUDIT.md) · [Plan](IMPLEMENTATION_PLAN.md)

MIT license, see [LICENSE](LICENSE).
