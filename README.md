# CareerSync AI

CareerSync AI finds real job listings, scores them against your profile, prepares a resume and cover letter for each application, and tracks everything from saved to offer. Nine agents do the work. **Nothing is sent to anyone until you approve it.**

**Built with:** Next.js, TypeScript, Tailwind CSS, FastAPI, PostgreSQL, Redis, Celery, LangGraph, MCP, Google Gemini and Docker.

[What it does](#what-it-does) · [Run it on your laptop](#run-it-on-your-laptop) · [Turn on AI](#turn-on-ai-optional-and-free) · [Fix common problems](#fix-common-problems) · [Put it on your own GitHub](#put-it-on-your-own-github) · [Add it to your resume](#add-it-to-your-resume) · [How it is built](#how-it-is-built)

## What it does

- **Dashboard:** counts, charts, skill gaps, reminders and recent agent activity
- **AI Agent Center:** start workflows, follow each step, see every tool call, connect your own MCP client
- **Jobs & Opportunities:** listings from Greenhouse, Lever, Ashby, Remotive and Arbeitnow without any key, Adzuna and USAJOBS with one, and jobs you add yourself
- **Resume & Interview Studio:** upload, build, edit, compare versions, export to PDF and Word, cover letters, mock interviews
- **Applications & Automation:** board and table, approvals, recruitment email, schedules
- **Profile & Settings:** profile, preferences, integrations, account, administration

The app works without any API key. A free Gemini key adds the AI writing and analysis.

Most companies do not let other software submit applications. For those, CareerSync prepares everything, links to the official page, and you confirm once you have submitted. It submits by itself only to Greenhouse boards whose owner gave you a key.

## Run it on your laptop

It runs on Windows, Mac and Linux. You do **not** need Docker, PostgreSQL, Redis or any API key: the start command brings its own database.

### Step 1: Install three tools

You need **Git**, **uv** (it installs Python for you) and **Node.js 22**.

**Windows** (PowerShell):

```powershell
winget install --id Git.Git -e
```

```powershell
winget install --id astral-sh.uv -e
```

```powershell
winget install --id OpenJS.NodeJS.22 -e
```

**Mac** (with [Homebrew](https://brew.sh/)):

```bash
brew install git uv node@22 && brew link --overwrite node@22
```

**Linux:** install Git with your package manager, then [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Node.js 22](https://nodejs.org/en/download).

**Close the terminal and open a new one**, then check that each command prints a version:

```bash
git --version
uv --version
node --version
```

### Step 2: Get the code

Click **Fork** at the top of this page on GitHub to make your own copy. Then download it, with your GitHub name in place of `YOUR-NAME`:

```bash
git clone https://github.com/YOUR-NAME/autonomous-job-seeker.git
```

```bash
cd autonomous-job-seeker
```

Run every command below from this folder. They are the same in PowerShell, CMD, Mac and Linux.

### Step 3: Install the backend

```bash
uv sync --project backend
```

### Step 4: Create your settings file

This makes a file named `.env` with fresh random secrets. Git ignores it, so it is never uploaded.

```bash
uv run --project backend python backend/scripts/generate_env.py
```

### Step 5: Install the frontend

```bash
npm --prefix frontend ci
```

### Step 6: Start the app

```bash
uv run --project backend python scripts/dev.py
```

The first start takes a minute or two, because it also creates the database. Wait for the line that starts with `Ready:`.

### Step 7: Open it

Go to **http://localhost:3000** and choose **Create an account**. The account exists only on your laptop. Fill in your profile, then start a job search in the **AI Agent Center**.

**To stop the app**, press Ctrl+C in the terminal. **To start it again**, run only step 6. Your data stays in the `.devdata` folder.

## Turn on AI (optional and free)

1. Sign in at https://aistudio.google.com/apikey and create an API key.
2. Open the file `.env` in the project folder and paste the key after the equals sign:

```ini
GEMINI_API_KEY=your-key-here
```

3. Save the file, stop the app with Ctrl+C and start it again (step 6).
4. In the **AI Agent Center**, start **Review my profile** to check that it works.

| | Without a key | With a Gemini key |
| --- | --- | --- |
| Finding jobs, match scores, tracking, approvals | Yes | Yes |
| Resume for a job | Built directly from your profile | Reworded for that job |
| Uploaded resume | Contact details, links and known skills | Full work history, education and projects |
| Cover letters and follow-up emails | You write them | Drafted for you |
| Match analysis, mock interviews, profile review, career plan | No | Yes |

**Know this before you use a free key:**

- **Privacy:** Google may use what is sent with a free key to improve its products, and people at Google may read it. Google asks you not to send personal information to the free service. CareerSync leaves your name, phone number, email address and links out of your profile data, but your work history and the text of uploaded resumes are sent. Use sample data if you do not want that, or turn on billing for your key. [More in SECURITY.md](SECURITY.md#your-data-and-other-companies).
- **Limits:** free keys allow a limited number of requests per minute and per day. [See yours](https://aistudio.google.com/rate-limit). If the day's quota is used up, AI features pause until midnight Pacific time and the rest keeps working.
- **Rules:** Google requires users of the API to be 18 or older.

To use another model, change `GEMINI_MODEL` in `.env`. Google lists the [models](https://aistudio.google.com/docs/models) and which are [free](https://aistudio.google.com/docs/pricing). Email, calendar and further job sources are also optional: see [credentials](DEPLOYMENT.md#credentials).

## Fix common problems

| Problem | What to do |
| --- | --- |
| `git`, `uv`, `node` or `npm` is not recognized | Close the terminal and open a new one. If it still fails, install that tool again (step 1) |
| PowerShell says running scripts is disabled when you use `npm` | Type `npm.cmd` instead of `npm` |
| `Port 8000 is already in use` (or 3000, 8100) | The app is already running in another terminal. Use that one, or press Ctrl+C there first |
| The database password is refused | Another PostgreSQL is using port 5432. Stop it, or put its address in `DATABASE_URL` in `.env` |
| `No .env file` | Run step 4 |
| `The frontend packages are missing` | Run step 5 |
| “Gemini is not connected” | Add the key to `.env` and restart the app |
| “Gemini rejected the configured API key” | Copy the key again, without spaces or quotation marks. A new key can take a minute to work |
| “Gemini is rate limited” or “quota is used up” | Wait a minute, or until midnight Pacific time for the daily quota |

## Put it on your own GitHub

If you forked the project in step 2, it is already on your GitHub. To save your own changes there, run these one at a time.

1. See what you changed. `.env` must **not** be in the list.

```bash
git status
```

2. Add and describe the changes.

```bash
git add -A
```

```bash
git commit -m "Describe what you changed"
```

3. Upload them.

```bash
git push
```

Never put API keys in any file except `.env`. If a key was uploaded by mistake, delete that key in Google AI Studio and create a new one: removing it from the file is not enough.

**Automatic tests:** open the **Actions** tab of your fork once and enable workflows. GitHub then tests each pull request and each push to `main`, including the Docker build.

## Add it to your resume

1. **Make it yours.** Add a feature, a job source or a design change, and commit it under your name. Employers look at the commits, and you will be asked what you did.
2. **Show it.** Add two or three screenshots to this README, with sample data instead of your real details.
3. **Describe the repository.** On GitHub, click the gear next to **About** and add a short description and topics such as `nextjs`, `fastapi`, `langgraph`, `mcp` and `gemini`.
4. **Pin it.** On your GitHub profile, choose **Customize your pins** and select this repository.
5. **Link it** on your resume and LinkedIn, and say that you built on an existing open-source project.

Example, to change so that it is true for you:

> **CareerSync AI** (Next.js, FastAPI, PostgreSQL, LangGraph, Gemini): Extended an open-source job-search assistant with *your feature*. Added *what you built*, with tests, and deployed it with Docker.

**To put it online**, follow [DEPLOYMENT.md](DEPLOYMENT.md). It needs a small server, which usually costs money. Read [SECURITY.md](SECURITY.md) before you let other people sign up.

## Run it with Docker

If you have Docker, this starts the production version instead. It needs the `.env` from step 4 and opens at http://localhost.

```bash
docker compose up -d --build
```

## How it is built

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
  Graph --> Gemini[Gemini API]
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

While the app runs, the API documentation is at http://localhost:8000/api/docs.

### Start the parts one by one

For development on one part. With your own PostgreSQL and Redis, put their addresses in `.env`. Otherwise keep the first command running. Run each in its own terminal from the `backend` folder:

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

Create an administrator, from the project folder:

```bash
uv run --directory backend python -m app.cli create-admin you@example.com "Your Name"
```

## More

[Status and open points](DEVELOPMENT_STATUS.md) · [Agents](AGENT_ARCHITECTURE.md) · [MCP](MCP_SETUP.md) · [API](API_DOCUMENTATION.md) · [Database](DATABASE_SCHEMA.md) · [Security](SECURITY.md) · [Testing](TESTING.md) · [Deployment](DEPLOYMENT.md) · [Audit](PROJECT_AUDIT.md) · [Plan](IMPLEMENTATION_PLAN.md)

MIT license, see [LICENSE](LICENSE). Keep that file, with its copyright line, in your copy.
