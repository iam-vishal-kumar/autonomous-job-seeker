"""Stand-ins for services on the internet."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app.providers.base import JobProvider, JobQuery, RawJob

PYTHON_AD = """We are hiring a Python developer for our payments team.

Requirements
- 2+ years of experience with Python
- FastAPI or Django
- PostgreSQL
- Docker and Kubernetes

Responsibilities
- Build and run REST APIs
- Review code"""


def listing(external_id: str, title: str, company: str, description: str, **extra) -> RawJob:
    url = f"https://jobs.example.com/{external_id}"
    return RawJob(
        external_id=external_id,
        title=title,
        company=company,
        description=description,
        apply_url=url,
        source_url=url,
        **extra,
    )


class FakeSource(JobProvider):
    key, name, homepage = "fake", "Fake source", "https://jobs.example.com"

    def __init__(self):
        self.fail, self.queries = None, []
        self.jobs = [
            listing("1", "Python Developer", "Blue Harbor", PYTHON_AD, location="Pune, India", work_mode="hybrid", employment_type="full_time"),
            listing("2", "Senior Java Architect", "Red Rock", "Requirements\n- 12+ years of experience with Java\n- Spring Boot\n- Oracle\n- Kafka",
                    location="Berlin, Germany", work_mode="onsite", employment_type="full_time"),
            listing("3", "Python Data Engineer", "Green Field", "Requirements\n- Python\n- Apache Spark\n- Airflow\n- AWS\n- PostgreSQL",
                    location="Remote", work_mode="remote", employment_type="contract"),
        ]  # fmt: skip

    def search(self, query: JobQuery, client) -> list[RawJob]:
        self.queries.append(query)
        if self.fail:
            raise self.fail
        return self.jobs


def _sample(schema: dict, defs: dict):
    """The smallest value that fits a JSON schema."""
    if "$ref" in schema:
        return _sample(defs[schema["$ref"].split("/")[-1]], defs)
    if "anyOf" in schema:
        return _sample(
            next((s for s in schema["anyOf"] if s.get("type") != "null"), schema["anyOf"][0]), defs
        )
    if "enum" in schema:
        return schema["enum"][0]
    kind = schema.get("type")
    if kind == "object":
        return {k: _sample(v, defs) for k, v in schema.get("properties", {}).items()}
    if kind == "array":
        return [_sample(schema["items"], defs)] if schema.get("items") else []
    return {"string": "Sample text", "integer": 5, "number": 5.0, "boolean": True}.get(kind)


class FakeGemini:
    """Speaks enough of the Interactions API to test how we call it. It proves nothing about the model's answers."""

    def __init__(self):
        self.reset()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                status, payload = outer._respond(body, dict(self.headers))
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reset(self):
        self.requests: list[dict] = []
        self.headers: list[dict] = []
        self.answers: dict[str, dict] = {}  # a property name that identifies the schema -> fields to return
        self.script: list = []  # exact responses, used before anything else

    def stop(self):
        self.server.shutdown()

    @staticmethod
    def answer(text: str, status: str = "completed") -> dict:
        return FakeGemini.interaction([{"type": "model_output", "content": [{"type": "text", "text": text}]}], status)

    @staticmethod
    def call(name: str, arguments: dict, call_id: str = "c1") -> dict:
        """What Gemini sends when it wants a tool: a signed thought, then the call."""
        return FakeGemini.interaction([
            {"type": "thought", "signature": "c2lnbmVk"},
            {"type": "function_call", "id": call_id, "name": name, "arguments": arguments, "signature": "Y2FsbA=="},
        ], "requires_action")  # fmt: skip

    @staticmethod
    def error(status: int, code: str, message: str = "no") -> tuple[int, dict]:
        return status, {"error": {"code": code, "message": message}}

    @staticmethod
    def interaction(steps: list[dict], status: str) -> dict:
        return {"id": "test", "status": status, "model": "gemini-helium", "steps": steps,
                "usage": {"total_input_tokens": 100, "total_output_tokens": 15, "total_thought_tokens": 5}}  # fmt: skip

    def _respond(self, body: dict, headers: dict) -> tuple[int, dict]:
        self.requests.append(body)
        self.headers.append({k.lower(): v for k, v in headers.items()})
        if self.script:
            step = self.script.pop(0)
            return step if isinstance(step, tuple) else (200, step)
        schema = (body.get("response_format") or {}).get("schema")
        if not schema:
            return 200, self.answer("Plain answer")
        answer = _sample(schema, schema.get("$defs", {}))
        for key, fields in self.answers.items():
            if key in schema["properties"]:
                answer |= fields
        return 200, self.answer(json.dumps(answer))
