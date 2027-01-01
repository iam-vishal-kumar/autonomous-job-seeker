# Security

| Area | What is done |
| --- | --- |
| Passwords | Argon2id, at least 10 characters. Unknown addresses take as long to reject as wrong passwords |
| Sessions | 15-minute access token kept in memory only. Refresh token in an HttpOnly, SameSite=Strict cookie, stored hashed, valid once. Using an old token again (after a 10-second allowance for parallel requests) ends the whole session |
| Isolation | Every query for personal data filters by the signed-in user. Tests try to reach another user's records through each API |
| Roles | `user` and `admin`. Administrators see accounts and system state, not other users' resumes, applications or email |
| Rate limits | Per address for sign-in, per user for everything, stricter for expensive actions. If Redis is down, sign-in limits still work inside each process |
| Input | Pydantic on the server and Zod in the browser. SQL only through SQLAlchemy |
| Uploads | PDF and DOCX up to 5 MB, checked by content, with limits against decompression bombs. Stored under random names outside the web root |
| Outgoing requests | Only to fixed provider addresses. A link that a user types is shown, never fetched by the server |
| OAuth | State bound to the user, PKCE, minimal scopes, tokens encrypted in the database |
| MCP | Signed token per server and scope, checked on every call and audited |
| Browser | Content security policy, no framing, API reached through the site's own address so no other origin is needed |
| Errors and logs | Users get a message and a request id. Keys, tokens and passwords are removed from logs |

## Approvals

Submitting an application and sending an email need an approval in the app. An approval stores a hash of exactly what you saw: resume version, letter, fields and address. If anything changes, it no longer counts. It works once and expires after 7 days. If a provider gives no clear answer, the application is **not** marked as submitted and is not retried on its own.

## Secrets

All secrets are in `.env`, which Git ignores. `backend/scripts/generate_env.py` creates random ones. The app refuses to start with missing, short or example secrets, and in production also without secure cookies or with the default database password. Changing `ENCRYPTION_KEY` disconnects email and calendar accounts. Changing `JWT_SECRET` signs everyone out.

## Your data and other companies

With a Gemini API key, the text needed for each task (parts of the profile, resume, job description or email) goes to Google. Names, phone numbers, email addresses and personal links from the profile are left out. Work history, education and the text of uploaded resumes are still sent and can identify a person.

**Free and paid keys differ.** With a free key, Google may use what is sent to improve its products, and people at Google may read it. Google asks developers not to send personal information to the free service. With billing turned on, Google does not use the content for that. Use a free key for trying the app with sample data, or if you accept this for your own resume.

Mailbox access reads messages that look like recruitment email. Deleting an account removes its records and files, but not backups or what employers already received.

## Known limits

- There is no password reset by email and no two-factor sign-in.
- Uploads are not scanned for viruses.
- The muted text colour #777A94 comes from the design brief. On light backgrounds its contrast is slightly under the WCAG AA value for small text.
- The app has not had an independent security review. Get one before you hold other people's data.
