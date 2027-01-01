"""The central orchestrator: one LangGraph graph that routes each run through its agents.

There are no cycles, so a run always ends. The recursion limit in runner.py is a second guard.
"""

from langgraph.graph import END, START, StateGraph

from app.agents import steps as s
from app.agents.base import RETRY, State
from app.core.config import get_settings


def _entry(state: State) -> str:
    return {
        "job_search": "load_profile", "profile_analysis": "load_profile", "application": "load_job",
        "interview_prep": "load_job", "career_plan": "measure_skill_gaps", "email_follow_up": "read_mailbox",
    }[state["workflow"]]  # fmt: skip


def _after_profile(state: State) -> str:
    return "understand_preferences" if state["workflow"] == "job_search" else "review_profile"


def _after_discovery(state: State) -> str:
    return "match_jobs" if state["job_ids"] else "report_search"


def _after_matching(state: State) -> str:
    if not state["shortlist"]:
        return "report_search"
    return "analyse_matches" if get_settings().ai_configured else _after_analysis(state)


def _after_analysis(state: State) -> str:
    return "prepare_applications" if state["params"].get("prepare_applications", True) else "report_search"


def _after_job(state: State) -> str:
    if state["workflow"] == "interview_prep":
        return "create_mock_interview"
    return "write_cover_letter" if state.get("resume_version_id") else "write_resume"


def _after_validation(state: State) -> str:
    return "finish_application" if state["problems"] else "request_approval"


def _after_decision(state: State) -> str:
    return "submit_application" if state["approved"] else "finish_application"


def _after_verification(state: State) -> str:
    return "schedule_follow_up" if state["outcome"]["confirmed"] else "finish_application"


def build(checkpointer=None):
    g = StateGraph(State)
    for node in (
        s.load_profile, s.understand_preferences, s.review_profile, s.discover_jobs, s.match_jobs, s.analyse_matches,
        s.prepare_applications, s.report_search, s.load_job, s.write_resume, s.write_cover_letter, s.draft_application,
        s.validate_application, s.request_approval, s.await_approval, s.submit_application, s.verify_submission,
        s.schedule_follow_up, s.finish_application, s.read_mailbox, s.draft_follow_ups, s.create_mock_interview,
        s.measure_skill_gaps, s.coach,
    ):  # fmt: skip
        g.add_node(node.__name__, node, retry_policy=RETRY)

    g.add_conditional_edges(START, _entry, ["load_profile", "load_job", "measure_skill_gaps", "read_mailbox"])

    g.add_conditional_edges("load_profile", _after_profile, ["understand_preferences", "review_profile"])
    g.add_edge("review_profile", END)
    g.add_edge("understand_preferences", "discover_jobs")
    g.add_conditional_edges("discover_jobs", _after_discovery, ["match_jobs", "report_search"])
    g.add_conditional_edges(
        "match_jobs", _after_matching, ["analyse_matches", "prepare_applications", "report_search"]
    )
    g.add_conditional_edges("analyse_matches", _after_analysis, ["prepare_applications", "report_search"])
    g.add_edge("prepare_applications", "report_search")
    g.add_edge("report_search", END)

    g.add_conditional_edges(
        "load_job", _after_job, ["write_resume", "write_cover_letter", "create_mock_interview"]
    )
    g.add_edge("write_resume", "write_cover_letter")
    g.add_edge("write_cover_letter", "draft_application")
    g.add_edge("draft_application", "validate_application")
    g.add_conditional_edges(
        "validate_application", _after_validation, ["request_approval", "finish_application"]
    )
    g.add_edge("request_approval", "await_approval")
    g.add_conditional_edges("await_approval", _after_decision, ["submit_application", "finish_application"])
    g.add_edge("submit_application", "verify_submission")
    g.add_conditional_edges(
        "verify_submission", _after_verification, ["schedule_follow_up", "finish_application"]
    )
    g.add_edge("schedule_follow_up", "finish_application")
    g.add_edge("finish_application", END)

    g.add_edge("create_mock_interview", END)
    g.add_edge("measure_skill_gaps", "coach")
    g.add_edge("coach", END)
    g.add_edge("read_mailbox", "draft_follow_ups")
    g.add_edge("draft_follow_ups", END)
    return g.compile(checkpointer=checkpointer)
