# Development status

Last updated 1 January 2027.

## Test results

| Check | Result |
| --- | --- |
| Backend tests, with real PostgreSQL 16 | 173 passed |
| Job board tests against the live services | 5 of 5 passed |
| Frontend component and API client tests | 24 passed |
| Browser tests against the production build (desktop and mobile, with axe) | 6 passed |
| Lint and type checks | No problems |
| `npm audit`, packages used in production | 0 known vulnerabilities |
| Fresh copy started with the README commands | Ready in 78 seconds with an empty database, and both main browser journeys passed |
| One real search with a test profile | 611 new jobs, then 272 scored and 3 applications prepared up to approval |

The job board, browser and fresh start checks ran before the switch to Gemini, which changed only wording on the pages. CI runs the browser tests again.

## Not verified

| Part | What was checked instead | How to verify it |
| --- | --- | --- |
| Docker images, Compose, HTTPS | Compose schema, Nginx syntax, image names exist, frontend production build runs | Push to GitHub (CI builds and tests the containers) or `docker compose up -d --build` |
| Real Redis | All tests ran against a stand-in with the same protocol | CI uses real Redis |
| Gemini | Requests and answers against a local stand-in. Google's real server was reached with an invalid key, and the app reported that correctly | Set `GEMINI_API_KEY`, then start **Review my profile** |
| Google and Microsoft sign-in, email, calendar | Same | Set the credentials, then connect an account in Integrations |
| Adzuna, USAJOBS | Same | Set the keys, then look at Jobs → Sources |
| Direct submission to Greenhouse | Same | Needs a key from an employer |

## Known limits

- No password reset by email, two-factor sign-in or virus scan of uploads.
- Tokens for MCP clients last 24 hours and cannot be revoked one by one.
- Hard time limits for background tasks work on Linux only. On Windows, steps and network calls have their own limits.
- A run that is retried continues with the profile it started with. Start a new run after changing the profile.
- The token count of an agent run leaves out what MCP servers use for writing.
- Skills are recognised from a built-in list, so scores are weaker for professions outside technology.
- Free Gemini keys have limits per minute and per day. The app retries short limits by itself and explains a used-up daily quota.
- A slow job board can time out. The search then continues with the others and shows the error under Sources.

## Acceptance

| | Requirement | State |
| --- | --- | --- |
| 1 | Existing project audited and preserved | Done |
| 2 | Accounts, sessions, roles, isolation | Done |
| 3 | Six modules, every control connected to the API | Done |
| 4 | Dashboard from the database | Done |
| 5 | Profile, education, experience, skills, projects, certifications | Done |
| 6 | Resume upload, versions, editing, PDF and DOCX export | Done |
| 7 | Real job listings, no invented ones | Done, five sources live |
| 8 | Match scores with explanation | Done |
| 9 | Nine agents, LangGraph, saved state, retries | Done; the AI steps need a key to verify |
| 10 | Seven MCP servers with authentication and audit | Done, over HTTP and stdio |
| 11 | Approval before anything leaves the app | Done |
| 12 | Application tracking, history, notes, reminders | Done |
| 13 | Scheduled automation, locks, dead letters | Done |
| 14 | Email and calendar | Built; needs credentials to verify |
| 15 | Resumes and letters written by Gemini | Built; needs a key to verify |
| 16 | Docker and deployment | Written; not yet run |
| 17 | Tests and documentation | Done |

## Next steps

1. Read the CI result of the pull request, above all the `docker` job.
2. Add a Gemini key and try each workflow marked “Needs Gemini”.
3. Add Google or Microsoft credentials and connect a test mailbox.
