"""Shared pieces of the job-source adapters."""

import hashlib
import html
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser

import httpx

USER_AGENT = "CareerSync/0.1 (job search client)"
TIMEOUT = httpx.Timeout(20.0, connect=8.0)


@dataclass
class JobQuery:
    keywords: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    remote_only: bool = False
    limit: int = 100

    def matches(self, title: str, description: str, location: str | None, work_mode: str | None) -> bool:
        """For sources without server-side search: every word of at least one keyword must appear in the
        title, or the whole phrase in the description."""
        if self.keywords:
            title_words = set(re.findall(r"[\w+#.]+", title.lower()))
            body = description.lower()
            if not any(
                set(re.findall(r"[\w+#.]+", k.lower())) <= title_words or k.lower() in body
                for k in self.keywords
            ):
                return False
        if self.remote_only and work_mode != "remote":
            return False
        if self.locations and work_mode != "remote":
            place = (location or "").lower()
            if not any(wanted.lower() in place for wanted in self.locations):
                return False
        return True


@dataclass
class RawJob:
    """A listing in our own terms, before it is stored."""

    external_id: str
    title: str
    company: str
    description: str
    apply_url: str
    source_url: str
    location: str | None = None
    work_mode: str | None = None
    employment_type: str | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str | None = None
    salary_text: str | None = None
    posted_at: datetime | None = None
    expires_at: datetime | None = None
    company_info: dict = field(default_factory=dict)


@dataclass
class ProviderStatus:
    configured: bool
    message: str


class JobProvider:
    key: str
    name: str
    kind: str = "public_api"
    homepage: str

    def status(self) -> ProviderStatus:
        return ProviderStatus(True, "Ready, no credentials needed")

    def search(self, query: JobQuery, client: httpx.Client) -> list[RawJob]:
        raise NotImplementedError


class _TextExtractor(HTMLParser):
    BLOCKS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skipping = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skipping += 1
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skipping = max(0, self.skipping - 1)
        elif tag in self.BLOCKS and tag != "li":
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skipping:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    """Plain text with line breaks and '- ' bullets. No markup from a source ever reaches the browser."""
    if re.search(r"&lt;/?[a-z]", markup):  # some APIs escape the HTML itself
        markup = html.unescape(markup)
    parser = _TextExtractor()
    parser.feed(markup)
    text = "".join(parser.parts).replace("\xa0", " ").replace("\x00", "")
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n")]
    merged: list[str] = []
    for line in lines:
        if line == "-":
            continue
        if merged and merged[-1] == "" and line == "":
            continue
        merged.append(line)
    return "\n".join(merged).strip()


def parse_datetime(value) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        if isinstance(value, int | float):
            return datetime.fromtimestamp(value / 1000 if value > 10_000_000_000 else value, UTC)
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except (ValueError, OverflowError, OSError):
        return None


_EMPLOYMENT = (
    ("internship", ("intern",)),
    ("contract", ("contract", "freelance", "temporary", "fixed-term", "fixedterm")),
    ("part_time", ("part",)),
    ("full_time", ("full", "permanent", "regular")),
)


def normalize_employment(*values: str | None) -> str | None:
    text = " ".join(v for v in values if v).lower()
    return next((name for name, words in _EMPLOYMENT if any(w in text for w in words)), None)


def normalize_work_mode(*values: str | None) -> str | None:
    text = " ".join(v for v in values if v).lower()
    for mode, words in (("hybrid", ("hybrid",)), ("remote", ("remote", "anywhere", "worldwide", "work from home")),
                        ("onsite", ("on-site", "onsite", "on site", "in office", "in-office"))):  # fmt: skip
        if any(w in text for w in words):
            return mode
    return None


_SALARY = re.compile(r"(?P<cur>[$€£₹]|USD|EUR|GBP|INR)?\s?(?P<num>\d[\d,]*(?:\.\d+)?)\s?(?P<k>[kK])?")
_CURRENCY = {"$": "USD", "€": "EUR", "£": "GBP", "₹": "INR"}


def parse_salary(text: str | None) -> tuple[int | None, int | None, str | None]:
    """Read a yearly range such as "$75k - $95k". Anything unclear stays text only."""
    if not text or re.search(r"(?i)hour|/hr|week|month|day", text):
        return None, None, None
    amounts, currency = [], None
    for match in _SALARY.finditer(text):
        value = float(match["num"].replace(",", "")) * (1000 if match["k"] else 1)
        if value >= 1000:
            amounts.append(int(value))
            currency = currency or _CURRENCY.get(match["cur"], match["cur"])
    if not amounts or not currency:
        return None, None, None
    return min(amounts[:2]), max(amounts[:2]), currency


def fingerprint(title: str, company: str, location: str | None) -> str:
    def norm(value: str) -> str:
        value = re.sub(r"\((?:m/?[wf]/?[dx]|f/?m/?[dx]?|all genders)[^)]*\)", "", value.lower())
        return " ".join(re.findall(r"[a-z0-9+#]+", value))

    raw = "|".join((norm(title), norm(company), norm(location or "")))
    return hashlib.sha256(raw.encode()).hexdigest()


def default_expiry(posted: datetime | None) -> datetime:
    """Sources rarely state an end date; an unseen listing lapses 45 days after it was last posted."""
    return max(posted or datetime.now(UTC), datetime.now(UTC) - timedelta(days=15)) + timedelta(days=45)


def get_json(client: httpx.Client, url: str, **kwargs):
    response = client.get(url, **kwargs)
    response.raise_for_status()
    return response.json()


def collect(boards: Iterable[str], fetch) -> list[RawJob]:
    """Query several company boards. One missing board must not hide the others."""
    boards = list(boards)
    jobs, failures = [], []
    for board in boards:
        try:
            jobs.extend(fetch(board))
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            failures.append(f"{board}: {type(exc).__name__}")
    if failures and len(failures) == len(boards):
        raise httpx.HTTPError("every configured board failed (" + "; ".join(failures) + ")")
    return jobs
