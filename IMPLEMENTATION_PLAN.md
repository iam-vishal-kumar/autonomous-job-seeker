# Implementation plan

| Phase | Content | State |
| --- | --- | --- |
| 1 | Audit | Done |
| 2 | Backend foundation, database, migrations | Done |
| 3 | Accounts and profile | Done |
| 4 | Job discovery and matching | Done |
| 5 | Gemini and the LangGraph agents | Done; not yet run with a real key |
| 6 | MCP servers and client | Done |
| 7 | Resumes, applications, approvals | Done |
| 8 | Email, calendar, background work | Done; not yet run with real accounts |
| 9 | Frontend | Done |
| 10 | Backend, frontend and browser tests | Done |
| 11 | Docker, Nginx, deployment | Written and checked; not yet run |
| 12 | Documentation and acceptance | Done |

## Main decisions

| Decision | Reason |
| --- | --- |
| One service layer used by API, MCP servers, agents and workers | Rules such as approvals exist once and cannot be bypassed by another route |
| Seven MCP servers in one process by default | One container instead of seven, while each keeps its own address, tokens and scopes. Each can also run alone |
| Scoring in plain code, Gemini only explains | The same input always gives the same score, at no cost |
| One application run per job | Each has its own approval, and one failure does not stop the others |
| Only public job board APIs | They are meant for this. No scraping, no logins, no CAPTCHAs |
| The browser talks only to the site's own address | Simple cookies, strict security headers, no API address in browser code |
| Gemini through Google's official library, no LangChain wrappers | It has a free tier, and LangChain added nothing that was needed here |

Open points are in [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).
