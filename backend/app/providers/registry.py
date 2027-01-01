"""One adapter per authorised job source. All use documented public or keyed APIs."""

import httpx

from app.core.config import get_settings
from app.providers.base import (
    JobProvider,
    JobQuery,
    ProviderStatus,
    RawJob,
    collect,
    get_json,
    html_to_text,
    normalize_employment,
    normalize_work_mode,
    parse_datetime,
    parse_salary,
)


class Remotive(JobProvider):
    key, name, homepage = "remotive", "Remotive", "https://remotive.com"

    def search(self, query: JobQuery, client: httpx.Client) -> list[RawJob]:
        jobs: dict[str, RawJob] = {}
        for keyword in query.keywords[:3] or [""]:
            params = {"limit": query.limit, **({"search": keyword} if keyword else {})}
            for item in get_json(client, "https://remotive.com/api/remote-jobs", params=params)["jobs"]:
                low, high, currency = parse_salary(item.get("salary"))
                job = RawJob(
                    external_id=str(item["id"]),
                    title=item["title"].strip(),
                    company=item["company_name"].strip(),
                    description=html_to_text(item["description"]),
                    apply_url=item["url"],
                    source_url=item["url"],
                    location=item.get("candidate_required_location") or "Remote",
                    work_mode="remote",
                    employment_type=normalize_employment(item.get("job_type")),
                    salary_min=low, salary_max=high, salary_currency=currency,
                    salary_text=item.get("salary") or None,
                    posted_at=parse_datetime(item.get("publication_date")),
                    company_info={"category": item.get("category")},
                )  # fmt: skip
                if query.matches(job.title, job.description, job.location, job.work_mode):
                    jobs[job.external_id] = job
        return list(jobs.values())


class Arbeitnow(JobProvider):
    key, name, homepage = "arbeitnow", "Arbeitnow", "https://www.arbeitnow.com"

    def search(self, query: JobQuery, client: httpx.Client) -> list[RawJob]:
        jobs = []
        for item in get_json(client, "https://www.arbeitnow.com/api/job-board-api", params={"page": 1})[
            "data"
        ]:
            job = RawJob(
                external_id=item["slug"],
                title=item["title"].strip(),
                company=item["company_name"].strip(),
                description=html_to_text(item["description"]),
                apply_url=item["url"],
                source_url=item["url"],
                location=item.get("location"),
                work_mode="remote" if item.get("remote") else normalize_work_mode(item["title"]),
                employment_type=normalize_employment(*item.get("job_types", []), item["title"]),
                posted_at=parse_datetime(item.get("created_at")),
            )
            if query.matches(job.title, job.description, job.location, job.work_mode):
                jobs.append(job)
        return jobs[: query.limit]


class Greenhouse(JobProvider):
    key, name, kind, homepage = (
        "greenhouse",
        "Greenhouse company boards",
        "company_careers",
        "https://www.greenhouse.com",
    )

    def status(self) -> ProviderStatus:
        boards = get_settings().greenhouse_boards
        return ProviderStatus(
            bool(boards), f"Boards: {', '.join(boards)}" if boards else "Set GREENHOUSE_BOARDS"
        )

    def search(self, query: JobQuery, client: httpx.Client) -> list[RawJob]:
        def fetch(board: str) -> list[RawJob]:
            url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
            found = []
            for item in get_json(client, url, params={"content": "true"})["jobs"]:
                location = (item.get("location") or {}).get("name")
                job = RawJob(
                    external_id=f"{board}:{item['id']}",
                    title=item["title"].strip(),
                    company=(item.get("company_name") or board.title()).strip(),
                    description=html_to_text(item.get("content") or ""),
                    apply_url=item["absolute_url"],
                    source_url=item["absolute_url"],
                    location=location,
                    work_mode=normalize_work_mode(location),
                    employment_type=normalize_employment(item["title"]) or "full_time",
                    posted_at=parse_datetime(item.get("first_published") or item.get("updated_at")),
                    expires_at=parse_datetime(item.get("application_deadline")),
                    company_info={
                        "board_token": board,
                        "departments": [d["name"] for d in item.get("departments", [])],
                    },
                )
                if query.matches(job.title, job.description, job.location, job.work_mode):
                    found.append(job)
            return found[: query.limit]

        return collect(get_settings().greenhouse_boards, fetch)


class Lever(JobProvider):
    key, name, kind, homepage = "lever", "Lever company boards", "company_careers", "https://www.lever.co"

    def status(self) -> ProviderStatus:
        sites = get_settings().lever_sites
        return ProviderStatus(bool(sites), f"Sites: {', '.join(sites)}" if sites else "Set LEVER_SITES")

    def search(self, query: JobQuery, client: httpx.Client) -> list[RawJob]:
        def fetch(site: str) -> list[RawJob]:
            found = []
            for item in get_json(client, f"https://api.lever.co/v0/postings/{site}", params={"mode": "json"}):
                categories = item.get("categories") or {}
                sections = [f"{s['text']}\n{html_to_text(s['content'])}" for s in item.get("lists", [])]
                salary = item.get("salaryRange") or {}
                yearly = salary.get("interval") == "per-year-salary"
                job = RawJob(
                    external_id=f"{site}:{item['id']}",
                    title=item["text"].strip(),
                    company=site.replace("-", " ").title(),
                    description="\n\n".join([item.get("descriptionPlain") or "", *sections,
                                             item.get("additionalPlain") or ""]).strip(),
                    apply_url=item.get("applyUrl") or item["hostedUrl"],
                    source_url=item["hostedUrl"],
                    location=categories.get("location"),
                    work_mode=normalize_work_mode(item.get("workplaceType"), categories.get("location")),
                    employment_type=normalize_employment(categories.get("commitment"), item["text"]),
                    salary_min=int(salary["min"]) if yearly and salary.get("min") else None,
                    salary_max=int(salary["max"]) if yearly and salary.get("max") else None,
                    salary_currency=salary.get("currency") if yearly else None,
                    posted_at=parse_datetime(item.get("createdAt")),
                    company_info={"site": site, "team": categories.get("team")},
                )  # fmt: skip
                if query.matches(job.title, job.description, job.location, job.work_mode):
                    found.append(job)
            return found[: query.limit]

        return collect(get_settings().lever_sites, fetch)


class Ashby(JobProvider):
    key, name, kind, homepage = "ashby", "Ashby company boards", "company_careers", "https://www.ashbyhq.com"

    def status(self) -> ProviderStatus:
        boards = get_settings().ashby_boards
        return ProviderStatus(bool(boards), f"Boards: {', '.join(boards)}" if boards else "Set ASHBY_BOARDS")

    def search(self, query: JobQuery, client: httpx.Client) -> list[RawJob]:
        def fetch(board: str) -> list[RawJob]:
            url = f"https://api.ashbyhq.com/posting-api/job-board/{board}"
            found = []
            for item in get_json(client, url, params={"includeCompensation": "true"})["jobs"]:
                if not item.get("isListed", True):
                    continue
                pay = (item.get("compensation") or {}).get("scrapeableCompensationSalarySummary")
                low, high, currency = parse_salary(pay)
                job = RawJob(
                    external_id=f"{board}:{item['id']}",
                    title=item["title"].strip(),
                    company=board.replace("-", " ").title(),
                    description=item.get("descriptionPlain") or html_to_text(item.get("descriptionHtml") or ""),
                    apply_url=item.get("applyUrl") or item["jobUrl"],
                    source_url=item["jobUrl"],
                    location=item.get("location"),
                    work_mode=normalize_work_mode(item.get("workplaceType")) or ("remote" if item.get("isRemote") else None),
                    employment_type=normalize_employment(item.get("employmentType")),
                    salary_min=low, salary_max=high, salary_currency=currency, salary_text=pay,
                    posted_at=parse_datetime(item.get("publishedAt")),
                    company_info={"board": board, "team": item.get("team")},
                )  # fmt: skip
                if query.matches(job.title, job.description, job.location, job.work_mode):
                    found.append(job)
            return found[: query.limit]

        return collect(get_settings().ashby_boards, fetch)


class Adzuna(JobProvider):
    key, name, kind, homepage = "adzuna", "Adzuna", "keyed_api", "https://developer.adzuna.com"
    CURRENCY = {
        "in": "INR",
        "gb": "GBP",
        "us": "USD",
        "au": "AUD",
        "ca": "CAD",
        "sg": "SGD",
        "de": "EUR",
        "fr": "EUR",
    }

    def status(self) -> ProviderStatus:
        s = get_settings()
        ready = bool(s.adzuna_app_id and s.adzuna_app_key)
        return ProviderStatus(ready, "Ready" if ready else "Needs ADZUNA_APP_ID and ADZUNA_APP_KEY")

    def search(self, query: JobQuery, client: httpx.Client) -> list[RawJob]:
        s = get_settings()
        url = f"https://api.adzuna.com/v1/api/jobs/{s.adzuna_country}/search/1"
        jobs: dict[str, RawJob] = {}
        for keyword in query.keywords[:3] or [""]:
            params = {
                "app_id": s.adzuna_app_id, "app_key": s.adzuna_app_key,
                "results_per_page": min(query.limit, 50), "content-type": "application/json",
                **({"what": keyword} if keyword else {}),
                **({"where": query.locations[0]} if query.locations else {}),
            }  # fmt: skip
            for item in get_json(client, url, params=params)["results"]:
                predicted = (
                    str(item.get("salary_is_predicted")) == "1"
                )  # an estimate, not the employer's figure
                location = (item.get("location") or {}).get("display_name")
                jobs[str(item["id"])] = RawJob(
                    external_id=str(item["id"]),
                    title=html_to_text(item["title"]),
                    company=(item.get("company") or {}).get("display_name") or "Not stated",
                    description=html_to_text(item["description"]),
                    apply_url=item["redirect_url"],
                    source_url=item["redirect_url"],
                    location=location,
                    work_mode=normalize_work_mode(item["title"], location),
                    employment_type=normalize_employment(
                        item.get("contract_time"), item.get("contract_type")
                    ),
                    salary_min=int(item["salary_min"]) if item.get("salary_min") and not predicted else None,
                    salary_max=int(item["salary_max"]) if item.get("salary_max") and not predicted else None,
                    salary_currency=None if predicted else self.CURRENCY.get(s.adzuna_country),
                    posted_at=parse_datetime(item.get("created")),
                )
        return list(jobs.values())


class UsaJobs(JobProvider):
    key, name, kind, homepage = (
        "usajobs",
        "USAJOBS (US government)",
        "government",
        "https://developer.usajobs.gov",
    )

    def status(self) -> ProviderStatus:
        s = get_settings()
        ready = bool(s.usajobs_email and s.usajobs_api_key)
        return ProviderStatus(ready, "Ready" if ready else "Needs USAJOBS_EMAIL and USAJOBS_API_KEY")

    def search(self, query: JobQuery, client: httpx.Client) -> list[RawJob]:
        s = get_settings()
        headers = {
            "Host": "data.usajobs.gov",
            "User-Agent": s.usajobs_email,
            "Authorization-Key": s.usajobs_api_key,
        }
        jobs: dict[str, RawJob] = {}
        for keyword in query.keywords[:3] or [""]:
            params = {"ResultsPerPage": min(query.limit, 100), **({"Keyword": keyword} if keyword else {}),
                      **({"LocationName": query.locations[0]} if query.locations else {})}  # fmt: skip
            data = get_json(client, "https://data.usajobs.gov/api/search", params=params, headers=headers)
            for item in data["SearchResult"]["SearchResultItems"]:
                post = item["MatchedObjectDescriptor"]
                details = (post.get("UserArea") or {}).get("Details") or {}
                pay = (post.get("PositionRemuneration") or [{}])[0]
                yearly = pay.get("RateIntervalCode") in ("PA", "Per Year")
                body = "\n\n".join(filter(None, [
                    details.get("JobSummary"), "\n".join(f"- {d}" for d in details.get("MajorDuties") or []),
                    "Requirements\n" + post["QualificationSummary"] if post.get("QualificationSummary") else None,
                ]))  # fmt: skip
                jobs[str(item["MatchedObjectId"])] = RawJob(
                    external_id=str(item["MatchedObjectId"]),
                    title=post["PositionTitle"],
                    company=post["OrganizationName"],
                    description=html_to_text(body),
                    apply_url=(post.get("ApplyURI") or [post["PositionURI"]])[0],
                    source_url=post["PositionURI"],
                    location=post.get("PositionLocationDisplay"),
                    work_mode="remote" if details.get("RemoteIndicator") else None,
                    employment_type=normalize_employment(
                        *(x.get("Name") for x in post.get("PositionSchedule") or [])
                    ),
                    salary_min=int(float(pay["MinimumRange"]))
                    if yearly and pay.get("MinimumRange")
                    else None,
                    salary_max=int(float(pay["MaximumRange"]))
                    if yearly and pay.get("MaximumRange")
                    else None,
                    salary_currency="USD" if yearly else None,
                    posted_at=parse_datetime(post.get("PublicationStartDate")),
                    expires_at=parse_datetime(post.get("ApplicationCloseDate")),
                )
        return list(jobs.values())


PROVIDERS: dict[str, JobProvider] = {
    p.key: p for p in (Remotive(), Arbeitnow(), Greenhouse(), Lever(), Ashby(), Adzuna(), UsaJobs())
}
