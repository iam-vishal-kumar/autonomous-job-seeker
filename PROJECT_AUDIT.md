# Project audit

State of the repository before implementation started, 31 December 2026.

| Item | Finding |
| --- | --- |
| Location | The brief names `D:\Vishal Project Directory\Agentic AI Automation System\…`. That folder does not exist on this computer. The work was done in the open repository, `D:\Github_Repos\autonomous-job-seeker` |
| History | One commit, `83e3695 Initial commit` |
| Files | `LICENSE` (MIT) and a `README.md` with only the project name |
| Existing code, database, tests | None. There was nothing to preserve, migrate or back up |

## Computer

| Available | Missing |
| --- | --- |
| Windows 11, Python 3.12, uv, Node.js 22, npm, Git, Chrome, Edge | Docker, WSL, PostgreSQL, Redis, a Claude API key, OAuth credentials |

## What followed from this

- PostgreSQL 16 from a Python package is used for development and tests. It is the real server.
- Redis is replaced by `fakeredis`, which speaks the Redis protocol but **is not Redis**.
- Docker files could be written and checked for errors, but not run. The CI workflow does that on GitHub.
- Everything that needs credentials was tested against local stand-ins only.

Nothing was deleted. `README.md` was replaced because it held only a title; `LICENSE` is unchanged.
