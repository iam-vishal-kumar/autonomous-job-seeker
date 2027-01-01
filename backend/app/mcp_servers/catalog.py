"""Which MCP servers exist, what each tool needs, and what each agent may use.

Shared by the servers (which enforce it) and the client (which requests only what it needs).
"""

SERVERS: dict[str, dict] = {
    "job-search": {
        "name": "Job Search",
        "description": "Search stored and live job listings, and save jobs.",
        "tools": {"search_jobs": "jobs:read", "get_job_details": "jobs:read", "save_job": "jobs:write",
                  "get_saved_jobs": "jobs:read"},
    },
    "profile": {
        "name": "Profile",
        "description": "Read and update the candidate's profile.",
        "tools": {"get_candidate_profile": "profile:read", "update_candidate_profile": "profile:write",
                  "get_candidate_skills": "profile:read", "get_candidate_experience": "profile:read"},
    },
    "resume": {
        "name": "Resume",
        "description": "Generate, edit and export resumes.",
        "tools": {"get_resume": "resume:read", "generate_resume": "resume:write", "update_resume": "resume:write",
                  "export_resume": "resume:read"},
    },
    "application": {
        "name": "Application",
        "description": "Prepare applications, ask for approval, submit approved ones and track them.",
        "tools": {"create_application_draft": "application:write", "get_application": "application:read",
                  "list_applications": "application:read", "request_application_approval": "application:write",
                  "submit_approved_application": "application:submit", "update_application_status": "application:write"},
    },
    "email": {
        "name": "Email",
        "description": "Search recruitment email, draft replies and send approved ones.",
        "tools": {"search_recruitment_emails": "email:read", "draft_email": "email:draft", "send_approved_email": "email:send"},
    },
    "calendar": {
        "name": "Calendar",
        "description": "Check availability and manage interviews.",
        "tools": {"get_calendar_availability": "calendar:read", "create_interview_event": "calendar:write",
                  "list_interview_events": "calendar:read"},
    },
    "database": {
        "name": "Database",
        "description": "Read and write an allow-listed set of the user's own records. No SQL.",
        "tools": {"read_authorized_records": "records:read", "create_authorized_records": "records:write",
                  "update_authorized_records": "records:write"},
    },
}  # fmt: skip

# Least privilege: an agent can only be given tokens for the tools listed here.
AGENT_TOOLS: dict[str, set[tuple[str, str]]] = {
    "profile_intelligence": {("profile", "get_candidate_profile")},
    "job_discovery": {("job-search", "search_jobs")},
    "job_matching": {("job-search", "get_job_details"), ("profile", "get_candidate_profile")},
    "resume": {("job-search", "get_job_details"), ("resume", "generate_resume")},
    "cover_letter": {("job-search", "get_job_details")},
    "application": {("application", "create_application_draft"), ("application", "request_application_approval"),
                    ("application", "submit_approved_application"), ("application", "get_application")},
    "email_follow_up": {("email", "search_recruitment_emails"), ("application", "list_applications")},
    "interview": {("job-search", "get_job_details"), ("calendar", "list_interview_events")},
    "career_coach": {("profile", "get_candidate_profile"), ("job-search", "search_jobs"), ("job-search", "get_job_details"),
                     ("database", "read_authorized_records")},
}  # fmt: skip


def scope_for(server: str, tool: str) -> str:
    return SERVERS[server]["tools"][tool]


def scopes_of(server: str) -> set[str]:
    return set(SERVERS[server]["tools"].values())
