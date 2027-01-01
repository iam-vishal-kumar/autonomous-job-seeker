"""Submitting applications through interfaces that explicitly allow it.

The Greenhouse Job Board API accepts applications when the employer has issued a key for its board.
Everything else is handled by the user on the employer's own site.
"""

import re
from dataclasses import dataclass

import httpx

from app.core.config import get_settings
from app.core.errors import AppError, UpstreamError
from app.models import Job
from app.providers.base import TIMEOUT, USER_AGENT

API = "https://boards-api.greenhouse.io/v1/boards"
MANUAL, GREENHOUSE = "external_portal", "greenhouse_api"


class SubmissionRejected(AppError):
    """The provider definitely did not accept the application, so it is safe to fix and retry."""

    status_code = 422
    code = "submission_rejected"


class SubmissionUnknown(UpstreamError):
    """No clear answer. It may have gone through, so it must not be retried automatically."""

    code = "submission_unknown"


@dataclass
class Receipt:
    reference: str


def method_for(job: Job) -> str:
    board = (job.company_info or {}).get("board_token")
    on_greenhouse = job.source.key == "greenhouse" and board in get_settings().greenhouse_submit_keys
    return GREENHOUSE if on_greenhouse else MANUAL


def _ids(job: Job) -> tuple[str, str]:
    board, _, number = job.external_id.partition(":")
    return board, number


def required_questions(job: Job, client: httpx.Client | None = None) -> list[dict]:
    """The form fields Greenhouse requires, beyond the ones we always send."""
    board, number = _ids(job)
    with client or httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}) as http:
        response = http.get(f"{API}/{board}/jobs/{number}", params={"questions": "true"})
        response.raise_for_status()
    standard = {
        "first_name",
        "last_name",
        "email",
        "phone",
        "resume",
        "resume_text",
        "cover_letter",
        "cover_letter_text",
    }
    questions = []
    for question in response.json().get("questions", []):
        names = [f["name"] for f in question.get("fields", [])]
        if question.get("required") and not standard & set(names):
            field = question["fields"][0]
            options = [{"label": v["label"], "value": str(v["value"])} for v in field.get("values") or []]
            questions.append(
                {"name": field["name"], "label": question["label"], "type": field["type"], "options": options}
            )
    return questions


def submit(
    job: Job, form: dict, resume_pdf: bytes, cover_letter: str | None, client: httpx.Client | None = None
) -> Receipt:
    board, number = _ids(job)
    key = get_settings().greenhouse_submit_keys[board]
    first, _, last = form["full_name"].strip().partition(" ")
    fields = {
        "first_name": first,
        "last_name": last or first,
        "email": form["email"],
        "phone": form.get("phone") or "",
    }
    if cover_letter:
        fields["cover_letter_text"] = cover_letter
    for name, value in (form.get("answers") or {}).items():
        if re.fullmatch(r"[\w\[\]]{1,80}", name):
            fields[name] = value
    try:
        with client or httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}) as http:
            response = http.post(f"{API}/{board}/jobs/{number}", auth=(key, ""), data=fields,
                                 files={"resume": ("resume.pdf", resume_pdf, "application/pdf")})  # fmt: skip
    except httpx.ConnectError as exc:
        raise SubmissionRejected("Could not connect to Greenhouse. Nothing was sent.") from exc
    except httpx.HTTPError as exc:
        raise SubmissionUnknown(
            "Greenhouse did not answer. Check with the employer before trying again."
        ) from exc
    if response.status_code in (200, 201):
        try:
            body = response.json()
        except ValueError:
            body = {}
        if body.get("error"):
            raise SubmissionRejected(f"Greenhouse refused the application: {str(body['error'])[:300]}")
        return Receipt(
            reference=str(body.get("id") or body.get("success") or f"greenhouse:{board}:{number}")[:300]
        )
    if response.status_code >= 500:
        raise SubmissionUnknown(
            f"Greenhouse failed ({response.status_code}). Check with the employer before trying again."
        )
    raise SubmissionRejected(
        f"Greenhouse refused the application ({response.status_code}): {response.text[:300]}"
    )
