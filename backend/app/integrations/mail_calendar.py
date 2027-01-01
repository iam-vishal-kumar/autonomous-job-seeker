"""Gmail / Google Calendar and Outlook / Microsoft Calendar behind one interface.

Every method returns only what the provider confirmed. Nothing is assumed to have worked.
"""

import base64
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage as MimeMessage
from email.utils import parseaddr

import httpx
from sqlalchemy.orm import Session

from app.core.errors import UpstreamError
from app.integrations import oauth
from app.providers.base import TIMEOUT, html_to_text, parse_datetime


@dataclass
class IncomingEmail:
    id: str
    sender: str
    subject: str
    snippet: str
    received_at: datetime


class Account:
    """A signed-in session with one provider."""

    def __init__(self, http: httpx.Client, provider: str):
        self.http, self.provider = http, provider

    def _send(self, method: str, url: str, accept: tuple[int, ...] = (), **kwargs) -> httpx.Response:
        """Send a request. Errors raise, except the status codes listed in `accept`."""
        try:
            response = self.http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise UpstreamError(
                f"Could not reach {self.provider.title()}", code="provider_unreachable"
            ) from exc
        if response.status_code >= 400 and response.status_code not in accept:
            raise UpstreamError(
                f"{self.provider.title()} answered with an error ({response.status_code})",
                code="provider_error",
            )
        return response


GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
GCAL = "https://www.googleapis.com/calendar/v3"
GRAPH = "https://graph.microsoft.com/v1.0/me"


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Google(Account):
    def search_mail(self, terms: list[str], days: int, limit: int) -> list[IncomingEmail]:
        words = " OR ".join(f'"{t}"' for t in terms)
        params = {"q": f"newer_than:{days}d in:inbox ({words})", "maxResults": limit}
        listing = self._send("GET", f"{GMAIL}/messages", params=params).json()
        found = []
        for item in listing.get("messages", []):
            params = [("format", "metadata"), ("metadataHeaders", "From"), ("metadataHeaders", "Subject")]
            message = self._send("GET", f"{GMAIL}/messages/{item['id']}", params=params).json()
            headers = {h["name"].lower(): h["value"] for h in message["payload"].get("headers", [])}
            found.append(IncomingEmail(message["id"], headers.get("from", ""), headers.get("subject", ""),
                                       html_to_text(message.get("snippet", "")), parse_datetime(int(message["internalDate"]))))  # fmt: skip
        return found

    @staticmethod
    def _raw(to: str, subject: str, body: str) -> str:
        mime = MimeMessage()
        mime["To"], mime["Subject"] = to, subject
        mime.set_content(body)
        return base64.urlsafe_b64encode(mime.as_bytes()).decode()

    def create_draft(self, to: str, subject: str, body: str) -> str:
        return self._send(
            "POST", f"{GMAIL}/drafts", json={"message": {"raw": self._raw(to, subject, body)}}
        ).json()["id"]

    def send_mail(self, to: str, subject: str, body: str) -> str:
        return self._send(
            "POST", f"{GMAIL}/messages/send", json={"raw": self._raw(to, subject, body)}
        ).json()["id"]

    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
        body = {"timeMin": _iso(start), "timeMax": _iso(end), "items": [{"id": "primary"}]}
        data = self._send("POST", f"{GCAL}/freeBusy", json=body).json()
        return [
            (parse_datetime(b["start"]), parse_datetime(b["end"]))
            for b in data["calendars"]["primary"].get("busy", [])
        ]

    def create_event(
        self,
        key: uuid.UUID,
        title: str,
        start: datetime,
        end: datetime,
        location: str | None,
        notes: str | None,
    ) -> str:
        # Our own id makes a repeated request return 409 instead of a second event.
        body = {"id": key.hex, "summary": title, "location": location or "", "description": notes or "",
                "start": {"dateTime": _iso(start)}, "end": {"dateTime": _iso(end)},
                "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 60}]}}  # fmt: skip
        response = self._send("POST", f"{GCAL}/calendars/primary/events", accept=(409,), json=body)
        if response.status_code == 409:
            response = self._send("PUT", f"{GCAL}/calendars/primary/events/{key.hex}", json=body)
        return response.json()["id"]

    def delete_event(self, event_id: str) -> None:
        self._send("DELETE", f"{GCAL}/calendars/primary/events/{event_id}", accept=(404, 410))


class Microsoft(Account):
    def search_mail(self, terms: list[str], days: int, limit: int) -> list[IncomingEmail]:
        words = " OR ".join(f'\\"{t}\\"' for t in terms)
        params = {
            "$search": f'"{words}"',
            "$top": limit,
            "$select": "id,from,subject,bodyPreview,receivedDateTime",
        }
        found = []
        for m in self._send("GET", f"{GRAPH}/messages", params=params).json()["value"]:
            received = parse_datetime(m["receivedDateTime"])
            if (datetime.now(UTC) - received).days <= days:  # $search cannot be combined with a date filter
                who = (m.get("from") or {}).get("emailAddress", {})
                sender = f"{who.get('name', '')} <{who.get('address', '')}>"
                found.append(
                    IncomingEmail(
                        m["id"], sender, m.get("subject") or "", m.get("bodyPreview") or "", received
                    )
                )
        return found

    @staticmethod
    def _message(to: str, subject: str, body: str) -> dict:
        return {"subject": subject, "body": {"contentType": "Text", "content": body},
                "toRecipients": [{"emailAddress": {"address": to}}]}  # fmt: skip

    def create_draft(self, to: str, subject: str, body: str) -> str:
        return self._send("POST", f"{GRAPH}/messages", json=self._message(to, subject, body)).json()["id"]

    def send_mail(self, to: str, subject: str, body: str) -> str:
        # sendMail returns no id, so create the message first and send that one.
        message_id = self.create_draft(to, subject, body)
        self._send("POST", f"{GRAPH}/messages/{message_id}/send")
        return message_id

    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
        params = {
            "startDateTime": _iso(start),
            "endDateTime": _iso(end),
            "$select": "start,end,showAs",
            "$top": 200,
        }
        events = self._send(
            "GET", f"{GRAPH}/calendarView", params=params, headers={"Prefer": 'outlook.timezone="UTC"'}
        ).json()
        return [(parse_datetime(e["start"]["dateTime"][:19]), parse_datetime(e["end"]["dateTime"][:19]))
                for e in events["value"] if e.get("showAs") != "free"]  # fmt: skip

    def create_event(
        self,
        key: uuid.UUID,
        title: str,
        start: datetime,
        end: datetime,
        location: str | None,
        notes: str | None,
    ) -> str:
        def at(value: datetime) -> dict:
            return {"dateTime": value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"}

        body = {"subject": title, "start": at(start), "end": at(end), "location": {"displayName": location or ""},
                "body": {"contentType": "Text", "content": notes or ""}, "reminderMinutesBeforeStart": 60,
                "transactionId": str(key)}  # fmt: skip
        return self._send("POST", f"{GRAPH}/events", json=body).json()["id"]

    def delete_event(self, event_id: str) -> None:
        self._send("DELETE", f"{GRAPH}/events/{event_id}", accept=(404,))


@contextmanager
def open_account(
    db: Session, user_id: uuid.UUID, provider: str | None = None, transport: httpx.BaseTransport | None = None
):
    connection = oauth.connection_for(db, user_id, provider)
    with httpx.Client(timeout=TIMEOUT, transport=transport) as http:
        token = oauth.access_token(db, connection, http)
        http.headers["Authorization"] = f"Bearer {token}"
        yield {"google": Google, "microsoft": Microsoft}[connection.provider](http, connection.provider)


def sender_domain(sender: str) -> str:
    return parseaddr(sender)[1].rpartition("@")[2].lower()
