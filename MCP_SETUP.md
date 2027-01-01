# MCP setup

CareerSync has seven MCP servers built with the official Python SDK. Its own agents use them, and you can connect your own MCP client, such as Claude Desktop or Claude Code.

<!-- generated:tools -->
| Server | Tool | Scope |
| --- | --- | --- |
| **Job Search** (`job-search`) | `search_jobs` | `jobs:read` |
| **Job Search** (`job-search`) | `get_job_details` | `jobs:read` |
| **Job Search** (`job-search`) | `save_job` | `jobs:write` |
| **Job Search** (`job-search`) | `get_saved_jobs` | `jobs:read` |
| **Profile** (`profile`) | `get_candidate_profile` | `profile:read` |
| **Profile** (`profile`) | `update_candidate_profile` | `profile:write` |
| **Profile** (`profile`) | `get_candidate_skills` | `profile:read` |
| **Profile** (`profile`) | `get_candidate_experience` | `profile:read` |
| **Resume** (`resume`) | `get_resume` | `resume:read` |
| **Resume** (`resume`) | `generate_resume` | `resume:write` |
| **Resume** (`resume`) | `update_resume` | `resume:write` |
| **Resume** (`resume`) | `export_resume` | `resume:read` |
| **Application** (`application`) | `create_application_draft` | `application:write` |
| **Application** (`application`) | `get_application` | `application:read` |
| **Application** (`application`) | `list_applications` | `application:read` |
| **Application** (`application`) | `request_application_approval` | `application:write` |
| **Application** (`application`) | `submit_approved_application` | `application:submit` |
| **Application** (`application`) | `update_application_status` | `application:write` |
| **Email** (`email`) | `search_recruitment_emails` | `email:read` |
| **Email** (`email`) | `draft_email` | `email:draft` |
| **Email** (`email`) | `send_approved_email` | `email:send` |
| **Calendar** (`calendar`) | `get_calendar_availability` | `calendar:read` |
| **Calendar** (`calendar`) | `create_interview_event` | `calendar:write` |
| **Calendar** (`calendar`) | `list_interview_events` | `calendar:read` |
| **Database** (`database`) | `read_authorized_records` | `records:read` |
| **Database** (`database`) | `create_authorized_records` | `records:write` |
| **Database** (`database`) | `update_authorized_records` | `records:write` |
<!-- /generated:tools -->

Every tool has a description, an input and an output schema, checks the token's scope and the user, returns errors as `[code] message`, and writes an audit record in which long texts are cut short.

The database server has no SQL, table names or user ids in its interface. A caller picks one of a fixed list of record types and only ever gets the token owner's rows.

## Start the servers

`scripts/dev.py` and Docker start all seven as one service. By hand, from `backend`:

```powershell
uv run python -m app.mcp_servers --http
```

They answer at `http://127.0.0.1:8100/<server>/mcp` (Streamable HTTP), for example `http://127.0.0.1:8100/job-search/mcp`. `http://127.0.0.1:8100/health` needs no token. In Docker the public address is `<SITE_URL>/mcp/<server>/mcp`.

Agents use HTTP when `MCP_TRANSPORT=http`. With `stdio` they start a server process for each call, which works without the service but takes seconds.

## Connect your own client

1. Open **AI Agent Center → MCP servers** and choose **Connect a client** on a server.
2. Choose the scopes. A token is for one server and one user, and works for 24 hours.
3. Add it to the client.

Claude Code:

```powershell
claude mcp add --transport http careersync-jobs http://127.0.0.1:8100/job-search/mcp --header "Authorization: Bearer YOUR_TOKEN"
```

A client that starts local programs (stdio), for example in `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "careersync-jobs": {
      "command": "uv",
      "args": ["run", "--project", "D:/path/to/autonomous-job-seeker/backend", "--directory", "D:/path/to/autonomous-job-seeker/backend", "python", "-m", "app.mcp_servers", "job-search"],
      "env": { "CAREERSYNC_MCP_TOKEN": "YOUR_TOKEN" }
    }
  }
}
```

## What a token cannot do

`submit_approved_application` and `send_approved_email` only work with an approval that you gave in the app for exactly that content. No tool can approve anything.

Tokens are not stored, so a single one cannot be revoked. It ends after 24 hours, when the account is deactivated, or for everyone when `MCP_TOKEN_SECRET` changes. An administrator can switch off a whole server on the settings page.
