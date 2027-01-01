"""The agents' steps. Each belongs to one agent and may only use that agent's MCP tools."""

import json
import uuid
from datetime import timedelta

from langgraph.types import interrupt
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import mcp_client
from app.agents.base import Step, agent_step
from app.ai import client as ai
from app.core.db import session_scope
from app.core.errors import AppError, Invalid
from app.core.security import now
from app.mcp_client import McpToolError
from app.mcp_servers.catalog import AGENT_TOOLS
from app.models import AgentApproval, Application, ApplicationStatus, EmailMessage, SkillGap
from app.services import applications, emails, interviews, matches, matching, resumes, runs
from app.services.notifications import notify

ANALYSE_TOP = 5
FOLLOW_UP_AFTER_DAYS = 7
MAX_FOLLOW_UPS = 3


# --- Profile Intelligence ----------------------------------------------------------


@agent_step("profile_intelligence")
def load_profile(step: Step):
    profile = step.call("profile", "get_candidate_profile")
    step.summary = (
        f"Profile is {profile['completeness']['percent']}% complete with {len(profile['skills'])} skills"
    )
    return {"profile": profile}


@agent_step("profile_intelligence")
def understand_preferences(step: Step):
    """Decide what to search for: the automation's keywords, else target roles, else the latest job title."""
    profile = step.state["profile"]
    keywords = (
        step.params.get("keywords")
        or profile["target_roles"]
        or [e["position"] for e in profile["experience"][:1]]
    )
    if not keywords:
        raise Invalid(
            "Add at least one target role to your profile, so the agent knows what to look for",
            code="profile_incomplete",
        )
    preferences = {
        "keywords": keywords[:5],
        "locations": (step.params.get("locations") or profile["preferred_locations"])[:5],
        "remote_only": profile["work_modes"] == ["remote"],
        "min_match_score": int(step.params.get("min_match_score", 60)),
    }
    step.summary = f"Searching for {', '.join(preferences['keywords'])}"
    return {"preferences": preferences}


class ProfileReview(BaseModel):
    overview: str
    strengths: list[str]
    gaps: list[str] = Field(description="Missing or weak parts of the profile itself")
    suggested_headline: str
    suggested_summary: str = Field(description="Two or three sentences built only from facts in the profile")
    suitable_roles: list[str]
    next_steps: list[str]


@agent_step("profile_intelligence")
def review_profile(step: Step):
    review, model = ai.generate(
        f"<candidate>\n{ai.as_json(step.state['profile'])}\n</candidate>\n\nReview this profile for a job search.",
        ProfileReview,
        system="You are a careful career adviser. Suggest wording, never new facts.",
    )
    step.summary = f"Found {len(review.strengths)} strengths and {len(review.gaps)} gaps"
    return {"result": {"review": review.model_dump(), "model": model}}


# --- Job Discovery -------------------------------------------------------------------


@agent_step("job_discovery")
def discover_jobs(step: Step):
    """Fetch, normalise, de-duplicate and store listings."""
    wanted = step.state["preferences"]
    found = step.call("job-search", "search_jobs", refresh=True, keywords=wanted["keywords"], locations=wanted["locations"],
                      work_mode="remote" if wanted["remote_only"] else None, limit=1)  # fmt: skip
    report = found["discovery"]
    failed = [f"{s['source']}: {s['detail']}" for s in report["sources"] if s.get("status") == "error"]
    step.summary = (
        f"{report['fetched']} fetched, {report['created']} new, {report['duplicates']} duplicates merged"
    )
    return {"discovery": report, "job_ids": found["discovered_job_ids"], "warnings": failed}


# --- Job Matching ----------------------------------------------------------------------


@agent_step("job_matching")
def match_jobs(step: Step):
    """Score the jobs, drop weak ones and ones already applied to, and keep the best."""
    threshold = step.state["preferences"]["min_match_score"]
    ids = [uuid.UUID(i) for i in step.state["job_ids"]]
    with session_scope() as db:
        scored = matching.match_jobs(db, step.user_id, ids)
        past_saved = select(Application.job_id).where(
            Application.user_id == step.user_id,
            Application.status.not_in(
                [ApplicationStatus.SAVED, ApplicationStatus.DISCOVERED, ApplicationStatus.MATCHED]
            ),
        )
        handled = set(db.scalars(past_saved))
        good = [m for m in scored if m.score >= threshold and m.job_id not in handled]
        shortlist = [{"job_id": str(m.job_id), "score": m.score} for m in good[:25]]
    step.summary = f"{len(good)} of {len(scored)} jobs reach {threshold}%"
    return {"shortlist": shortlist, "result": {"scored": len(scored), "relevant": len(good), "prepared": 0}}


@agent_step("job_matching")
def analyse_matches(step: Step):
    """Add Claude's reading of the fit for the best few. A failure here never stops the search."""
    done, warnings = 0, []
    for item in step.state["shortlist"][:ANALYSE_TOP]:
        try:
            with session_scope() as db:
                matches.analyze(db, step.user_id, uuid.UUID(item["job_id"]))
            done += 1
        except AppError as exc:
            warnings.append(f"AI analysis stopped: {exc.message}")
            break
    step.summary = f"Analysed the top {done} matches"
    return {"warnings": warnings}


# --- Resume and Cover Letter --------------------------------------------------------------


@agent_step("resume")
def write_resume(step: Step):
    version = step.call("resume", "generate_resume", job_id=step.params["job_id"])
    step.summary = f"Wrote {version['title']} (version {version['version']}, by {version['generator']})"
    return {
        "resume_version_id": version["version_id"],
        "warnings": [version["note"]] if version["note"] else [],
    }


@agent_step("cover_letter")
def write_cover_letter(step: Step):
    try:
        with session_scope() as db:
            letter = resumes.generate_cover_letter(db, step.user_id, uuid.UUID(step.params["job_id"]))
            letter_id = str(letter.id)
    except AppError as exc:
        if exc.code not in ("ai_not_configured", "ai_unsupported_claims", "ai_refused", "ai_bad_output"):
            raise
        step.summary = "Continued without a cover letter"
        return {"cover_letter_id": None, "warnings": [f"No cover letter: {exc.message}"]}
    step.summary = "Wrote a cover letter"
    return {"cover_letter_id": letter_id}


# --- Application ------------------------------------------------------------------------------


@agent_step("application")
def prepare_applications(step: Step):
    """Start one application run per shortlisted job, up to the daily limit."""
    limit = int(step.params.get("max_applications", 3))
    started = []
    with session_scope() as db:
        room = max(0, limit - runs.applications_started_today(db, step.user_id))
        for item in step.state["shortlist"][:room]:
            run = runs.start_run(db, step.user_id, "application", {"job_id": item["job_id"]}, trigger="agent",
                                 parent_run_id=step.run_id, idempotency_key=f"application:{step.run_id}:{item['job_id']}")  # fmt: skip
            started.append(str(run.id))
    step.summary = f"Preparing {len(started)} applications (daily limit {limit})"
    return {"child_runs": started, "result": step.state["result"] | {"prepared": len(started)}}


@agent_step("application")
def report_search(step: Step):
    result = step.state.get("result") or {"scored": 0, "relevant": 0, "prepared": 0}
    with session_scope() as db:
        notify(db, step.user_id, "agent", f"Job search finished: {result['relevant']} relevant jobs",
               body=f"{result['prepared']} applications are being prepared for your approval." if result["prepared"] else None,
               link="/jobs?sort=score", dedupe_key=f"run:{step.run_id}")  # fmt: skip
    step.summary = f"{result['relevant']} relevant, {result['prepared']} being prepared"
    return {"result": result | {"new_jobs": step.state["discovery"]["created"]}}


@agent_step("job_matching")
def load_job(step: Step):
    job = step.call("job-search", "get_job_details", job_id=step.params["job_id"])
    if not job["is_active"] and step.state["workflow"] == "application":
        raise Invalid("This listing has expired", code="job_expired")
    step.summary = f"{job['title']} at {job['company']}"
    return {"job": {k: job[k] for k in ("id", "title", "company", "apply_url")},
            "resume_version_id": step.params.get("resume_version_id")}  # fmt: skip


@agent_step("application")
def draft_application(step: Step):
    app = step.call("application", "create_application_draft", job_id=step.params["job_id"],
                    resume_version_id=step.state.get("resume_version_id"), cover_letter_id=step.state.get("cover_letter_id"))  # fmt: skip
    step.summary = f"Draft ready for {app['company']}"
    return {"application_id": app["id"]}


@agent_step("application")
def validate_application(step: Step):
    with session_scope() as db:
        app = applications.get_application(db, step.user_id, uuid.UUID(step.state["application_id"]))
        found = applications.problems(db, app)
        if found:
            notify(db, step.user_id, "action", f"Your application to {app.job.company} needs information",
                   body="; ".join(found)[:1000], link=f"/applications?open={app.id}", application_id=app.id,
                   dedupe_key=f"needs-info:{step.run_id}")  # fmt: skip
    step.summary = f"{len(found)} things missing" if found else "Everything needed is there"
    return {"problems": found}


@agent_step("application")
def request_approval(step: Step):
    try:
        approval = step.call(
            "application", "request_application_approval", application_id=step.state["application_id"]
        )
        approval_id = approval["approval_id"]
    except McpToolError:
        # A retry after the request was saved: carry on with the one that is open.
        with session_scope() as db:
            approval_id = db.scalar(
                select(AgentApproval.id).where(
                    AgentApproval.run_id == step.run_id, AgentApproval.status == "pending"
                )
            )
        if approval_id is None:
            raise
    step.summary = "Asked for your approval"
    return {"approval_id": str(approval_id)}


@agent_step("application")
def await_approval(step: Step):
    """Pause until the user decides. The answer is read from the database, not from whoever resumed the run."""
    interrupt({"approval_id": step.state["approval_id"]})
    with session_scope() as db:
        approval = db.get(AgentApproval, uuid.UUID(step.state["approval_id"]))
        approved = approval is not None and approval.user_id == step.user_id and approval.status == "approved"
        step.summary = (
            "You approved it" if approved else f"Not approved ({approval.status if approval else 'removed'})"
        )
    return {"approved": approved}


@agent_step("application")
def submit_application(step: Step):
    try:
        outcome = step.call(
            "application", "submit_approved_application", application_id=step.state["application_id"]
        )
    except McpToolError as exc:
        outcome = {
            "outcome": "unknown" if exc.code in ("approval_used", "submission_unknown") else "failed",
            "message": exc.message,
        }
    texts = {"submitted": "The provider confirmed the application", "already_submitted": "Already submitted",
             "needs_user": "Finish it on the employer's site", "failed": "Not submitted",
             "unknown": "No clear answer from the provider. Check before trying again."}  # fmt: skip
    step.summary = texts[outcome["outcome"]]
    return {"outcome": outcome, "warnings": [outcome["message"]] if outcome.get("message") else []}


@agent_step("application")
def verify_submission(step: Step):
    """Check the saved record instead of trusting the previous step."""
    app = step.call("application", "get_application", application_id=step.state["application_id"])
    confirmed = app["submitted_at"] is not None and app["confirmed_by"] is not None
    step.summary = f"Recorded as {app['status'].replace('_', ' ')}"
    return {"outcome": step.state["outcome"] | {"confirmed": confirmed, "status": app["status"]}}


@agent_step("application")
def schedule_follow_up(step: Step):
    due = now() + timedelta(days=FOLLOW_UP_AFTER_DAYS)
    with session_scope() as db:
        app = applications.get_application(db, step.user_id, uuid.UUID(step.state["application_id"]))
        applications.add_reminder(
            db, app, due, f"Follow up with {app.job.company}", dedupe_key=f"followup:{app.id}", actor="agent"
        )
    step.summary = f"Reminder set for {due:%d %b %Y}"


@agent_step("application")
def finish_application(step: Step):
    state = step.state
    if state.get("problems"):
        outcome = {"outcome": "needs_information", "problems": state["problems"]}
    elif not state.get("approved"):
        outcome = {"outcome": "not_approved"}
    else:
        outcome = state["outcome"]
    step.summary = outcome["outcome"].replace("_", " ").capitalize()
    return {"result": outcome | {"application_id": state.get("application_id"), "job": state["job"]}}


# --- Email Follow-up ------------------------------------------------------------------------------


@agent_step("email_follow_up")
def read_mailbox(step: Step):
    try:
        found = step.call("email", "search_recruitment_emails", refresh=True, limit=20)
    except McpToolError as exc:
        if exc.code != "account_not_connected":
            raise
        step.summary = "No mailbox connected"
        return {"result": {"emails": 0, "drafts": []}, "warnings": [exc.message]}
    synced = found["synced"] or {}
    step.summary = f"{found['total']} recruitment emails on record"
    return {"result": {"emails": found["total"], "synced": synced, "drafts": []}}


@agent_step("email_follow_up")
def draft_follow_ups(step: Step):
    """Draft a follow-up for applications that have been quiet for a week. Drafts wait for the user."""
    quiet_since = now() - timedelta(days=FOLLOW_UP_AFTER_DAYS)
    with session_scope() as db:
        answered = select(EmailMessage.application_id).where(
            EmailMessage.user_id == step.user_id, EmailMessage.application_id.is_not(None),
            EmailMessage.received_at > quiet_since)  # fmt: skip
        quiet = list(db.scalars(
            select(Application.id)
            .where(Application.user_id == step.user_id, Application.status == ApplicationStatus.APPLIED,
                   Application.submitted_at < quiet_since, Application.id.not_in(answered))
            .order_by(Application.submitted_at)
        ))  # fmt: skip
        open_drafts = {d.application_id for d in emails.list_drafts(db, step.user_id) if d.status != "sent"}
    todo = [i for i in quiet if i not in open_drafts][:MAX_FOLLOW_UPS]
    result = step.state["result"] | {"quiet_applications": len(quiet)}
    if not todo:
        step.summary = "Nothing needs a follow-up"
        return {"result": result}
    drafts, warnings = [], []
    for application_id in todo:
        try:
            with session_scope() as db:
                drafts.append(str(emails.write_follow_up(db, step.user_id, application_id).id))
        except AppError as exc:
            warnings.append(f"Follow-up not drafted: {exc.message}")
            if exc.code == "ai_not_configured":
                break
    if drafts:
        with session_scope() as db:
            notify(db, step.user_id, "action", f"{len(drafts)} follow-up drafts to review",
                   link="/applications?tab=email", dedupe_key=f"run:{step.run_id}")  # fmt: skip
    step.summary = f"Drafted {len(drafts)} follow-ups"
    return {"result": result | {"drafts": drafts}, "warnings": warnings}


# --- Interview ----------------------------------------------------------------------------------------


@agent_step("interview")
def create_mock_interview(step: Step):
    with session_scope() as db:
        mock = interviews.start_mock(db, step.user_id, job_id=uuid.UUID(step.params["job_id"]), role=None)
        result = {"mock_interview_id": str(mock.id), "questions": len(mock.questions)}
    step.summary = f"Prepared {result['questions']} questions"
    return {"result": result}


# --- Career Coach ----------------------------------------------------------------------------------------


@agent_step("career_coach")
def measure_skill_gaps(step: Step):
    with session_scope() as db:
        matching.match_jobs(db, step.user_id)
        gaps = db.scalars(
            select(SkillGap)
            .where(SkillGap.user_id == step.user_id)
            .order_by(SkillGap.job_count.desc())
            .limit(10)
        )
        found = [{"skill": g.skill, "job_count": g.job_count} for g in gaps]
    step.summary = f"{len(found)} skill gaps in your best matches"
    return {"result": {"gaps": found}}


@agent_step("career_coach")
def coach(step: Step):
    """Claude decides which records to read. Its tools are the coach's MCP tools, and nothing else."""
    allowed = AGENT_TOOLS["career_coach"]
    server_of, tools = {}, []
    for server in sorted({s for s, _ in allowed}):
        for tool in mcp_client.discover(step.user_id, server):
            if (server, tool["name"]) in allowed:
                server_of[tool["name"]] = server
                tools.append({k: tool[k] for k in ("name", "description", "input_schema")})

    def execute(name: str, arguments: dict) -> tuple[str, bool]:
        if name not in server_of:
            return "Unknown tool", True
        if name == "search_jobs":
            arguments.pop("refresh", None)  # reading stored jobs is enough here, and fast
        try:
            text = json.dumps(step.call(server_of[name], name, **arguments), ensure_ascii=False)
        except AppError as exc:
            return exc.message, True
        return (text if len(text) < 30_000 else text[:30_000] + "... (cut)"), False

    answer = ai.run_tools(
        f"The candidate's most common missing skills: {ai.as_json(step.state['result']['gaps'])}\n\n"
        "Look at their profile and best-matching jobs, then write a learning plan for the next 8 weeks.",
        tools,
        execute,
        system="You are a career coach. Write Markdown: a short summary, the 3-5 skills that matter most and why, a week-by-week "
        "plan with one small project, and what to add to the profile when done. Do not invent courses, links or statistics.",
    )
    step.summary = f"Wrote a learning plan after {len(answer.calls)} lookups"
    return {"result": step.state["result"] | {"plan": answer.text, "lookups": answer.calls}}
