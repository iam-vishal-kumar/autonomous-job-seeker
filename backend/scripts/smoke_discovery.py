"""Query the real job sources once and print what came back. Writes to the configured database."""

import sys
import time

from app.core.db import session_scope
from app.models import Job
from app.providers.base import JobQuery
from app.services.jobs import discover_jobs

if __name__ == "__main__":
    started = time.time()
    with session_scope() as db:
        report = discover_jobs(db, JobQuery(keywords=sys.argv[1:] or ["software engineer"], limit=60))
        for source in report.sources:
            print(source)
        print(f"fetched={report.fetched} created={report.created} updated={report.updated} "
              f"duplicates={report.duplicates} in {time.time() - started:.1f}s")
        for job in db.query(Job).filter(Job.id.in_(report.job_ids[:400])).limit(6):
            print("-", job.title, "|", job.company, "|", job.location, "|", job.work_mode, job.employment_type,
                  job.experience_level, job.min_years, "|", job.salary_min, job.salary_max, job.salary_currency,
                  "|", job.required_skills[:8])
