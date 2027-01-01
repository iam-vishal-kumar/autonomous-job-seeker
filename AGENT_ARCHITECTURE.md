# Agent architecture

Nine agents work inside one LangGraph graph (`backend/app/agents/graph.py`). Each step belongs to one agent, and an agent can only call the MCP tools listed for it here. The list is enforced twice: the client only asks for tokens with those scopes, and the MCP server checks the scope of every call.

<!-- generated:agents -->
| Agent | Job | MCP tools it may use |
| --- | --- | --- |
| **Profile Intelligence** | Reads your profile, works out what to search for and points out gaps. | `profile.get_candidate_profile` |
| **Job Discovery** | Fetches listings from the configured sources, cleans them up and removes duplicates. | `job-search.search_jobs` |
| **Job Matching** | Scores jobs against your profile and explains each score. | `job-search.get_job_details`, `profile.get_candidate_profile` |
| **Resume** | Writes a resume for one job, using only facts from your profile. | `job-search.get_job_details`, `resume.generate_resume` |
| **Cover Letter** | Writes a cover letter for one job, using only facts from your profile. | `job-search.get_job_details` |
| **Application** | Prepares applications, asks for your approval and submits approved ones. | `application.create_application_draft`, `application.get_application`, `application.request_application_approval`, `application.submit_approved_application` |
| **Email Follow-up** | Sorts recruitment email and drafts follow-ups for you to approve. | `application.list_applications`, `email.search_recruitment_emails` |
| **Interview** | Creates practice interviews for a specific job. | `calendar.list_interview_events`, `job-search.get_job_details` |
| **Career Coach** | Turns your skill gaps into a learning plan. | `database.read_authorized_records`, `job-search.get_job_details`, `job-search.search_jobs`, `profile.get_candidate_profile` |
<!-- /generated:agents -->

## The graph

`params.workflow` chooses the entry point: `job_search`, `application`, `profile_analysis`, `email_follow_up`, `interview_prep` or `career_plan`. Dotted arrows are conditional.

<!-- generated:graph -->
```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	load_profile(load_profile)
	understand_preferences(understand_preferences)
	review_profile(review_profile)
	discover_jobs(discover_jobs)
	match_jobs(match_jobs)
	analyse_matches(analyse_matches)
	prepare_applications(prepare_applications)
	report_search(report_search)
	load_job(load_job)
	write_resume(write_resume)
	write_cover_letter(write_cover_letter)
	draft_application(draft_application)
	validate_application(validate_application)
	request_approval(request_approval)
	await_approval(await_approval)
	submit_application(submit_application)
	verify_submission(verify_submission)
	schedule_follow_up(schedule_follow_up)
	finish_application(finish_application)
	read_mailbox(read_mailbox)
	draft_follow_ups(draft_follow_ups)
	create_mock_interview(create_mock_interview)
	measure_skill_gaps(measure_skill_gaps)
	coach(coach)
	__end__([<p>__end__</p>]):::last
	__start__ -.-> load_job;
	__start__ -.-> load_profile;
	__start__ -.-> measure_skill_gaps;
	__start__ -.-> read_mailbox;
	analyse_matches -.-> prepare_applications;
	analyse_matches -.-> report_search;
	await_approval -.-> finish_application;
	await_approval -.-> submit_application;
	discover_jobs -.-> match_jobs;
	discover_jobs -.-> report_search;
	draft_application --> validate_application;
	load_job -.-> create_mock_interview;
	load_job -.-> write_cover_letter;
	load_job -.-> write_resume;
	load_profile -.-> review_profile;
	load_profile -.-> understand_preferences;
	match_jobs -.-> analyse_matches;
	match_jobs -.-> prepare_applications;
	match_jobs -.-> report_search;
	measure_skill_gaps --> coach;
	prepare_applications --> report_search;
	read_mailbox --> draft_follow_ups;
	request_approval --> await_approval;
	schedule_follow_up --> finish_application;
	submit_application --> verify_submission;
	understand_preferences --> discover_jobs;
	validate_application -.-> finish_application;
	validate_application -.-> request_approval;
	verify_submission -.-> finish_application;
	verify_submission -.-> schedule_follow_up;
	write_cover_letter --> draft_application;
	write_resume --> write_cover_letter;
	coach --> __end__;
	create_mock_interview --> __end__;
	draft_follow_ups --> __end__;
	finish_application --> __end__;
	report_search --> __end__;
	review_profile --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
<!-- /generated:graph -->

A job search does not submit anything. It starts one separate `application` run per chosen job, so each has its own approval, history and failures.

## How a run works

1. The API or the scheduler creates an `agent_runs` row with an idempotency key and queues it in Celery.
2. A worker takes a distributed lock for the run, so it is never executed twice at once.
3. LangGraph executes the steps and saves the state to PostgreSQL after each one (`PostgresSaver`, thread id = run id).
4. Every step writes an `agent_tasks` row, every tool call an `mcp_tool_audit_logs` row. The AI Agent Center shows both.
5. At `await_approval` the graph interrupts. The worker is free. Your decision queues the run again and it continues from that point, days later if need be.

| Concern | Solution |
| --- | --- |
| Endless loops | The graph has no cycles, stops after 25 steps, and Gemini's tool loop is limited to 8 turns |
| Temporary failures | Up to 3 attempts with growing pauses, continuing from the failed step rather than the start |
| Hanging steps | 300 seconds per step, plus timeouts on every network call |
| A worker that dies | The task is delivered again, and `sweep_runs` picks up abandoned runs every 5 minutes |
| Permanent failures | The run is marked failed with a readable reason, and the task is recorded in `dead_letter_tasks` for administrators |
| Cancelling | Checked before every step |
| Two users | The user id comes from the run and is inside each MCP token, never from Gemini |

## Where Gemini is used, and where it is not

Discovery, cleaning, duplicate detection, scoring, validation, approvals, submission and the sorting of recruitment email are ordinary code. Email is sorted by keyword rules (`categorize` in `app/services/emails.py`). Gemini writes and judges text: reading uploaded resumes, match analysis, resumes, cover letters, follow-up emails, mock interviews, profile reviews and career plans. Only the Career Coach lets Gemini choose which tools to call. Without an API key the first group keeps working, and the application workflow continues without a letter and says so.

- Requests use Google's official `google-genai` library (Interactions API) with structured outputs, validated by Pydantic. `store=false` tells Google not to keep requests for later turns.
- **Contact details stay on the server.** Your name, phone number, email address and personal links are taken out of the profile before it is sent, and email addresses are removed from all text. Your name is added to letters and emails afterwards. An uploaded resume loses its email address, phone number, LinkedIn and GitHub links, but the name and other text in it are sent.
- **Facts are checked after writing.** Employers, titles, dates, degrees and certificates in a resume always come from the database; Gemini can only reword and reorder. `app/services/facts.py` then looks for numbers and known skills that your profile does not contain. A reworded passage with any of them is dropped and your own wording kept. A cover letter gets one more try and is then discarded. This cannot catch every exaggeration in free text, so read each document before you approve it.
- Job descriptions and emails are untrusted text. They are marked as data in prompts, and no agent that reads them can submit or send: that needs an approval recorded by you.

## Match score

`app/services/matching.py` compares skills (45), role (15), experience (15), location (10), projects (5), employment type (5) and education (5). Parts with no data are left out and the rest scaled up; if little is known, the score is capped. Gemini can add an explanation but does not change the number. The score describes the fit between two texts. It is not a chance of being hired.
