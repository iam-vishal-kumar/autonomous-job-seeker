"""The agents as the user sees them."""

from app.mcp_servers.catalog import AGENT_TOOLS

AGENTS = {
    "profile_intelligence": ("Profile Intelligence", "Reads your profile, works out what to search for and points out gaps."),
    "job_discovery": ("Job Discovery", "Fetches listings from the configured sources, cleans them up and removes duplicates."),
    "job_matching": ("Job Matching", "Scores jobs against your profile and explains each score."),
    "resume": ("Resume", "Writes a resume for one job, using only facts from your profile."),
    "cover_letter": ("Cover Letter", "Writes a cover letter for one job, using only facts from your profile."),
    "application": ("Application", "Prepares applications, asks for your approval and submits approved ones."),
    "email_follow_up": ("Email Follow-up", "Sorts recruitment email and drafts follow-ups for you to approve."),
    "interview": ("Interview", "Creates practice interviews for a specific job."),
    "career_coach": ("Career Coach", "Turns your skill gaps into a learning plan."),
}  # fmt: skip


def describe() -> list[dict]:
    return [
        {"key": key, "name": name, "description": text,
         "tools": sorted(f"{server}.{tool}" for server, tool in AGENT_TOOLS.get(key, ()))}
        for key, (name, text) in AGENTS.items()
    ]  # fmt: skip
