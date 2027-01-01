"""Finds known skills in free text, with no AI involved, so matching stays explainable."""

import re
from functools import lru_cache

# canonical name -> other spellings
SKILLS: dict[str, tuple[str, ...]] = {
    # languages
    "Python": ("python3",), "Java": (), "JavaScript": ("java script", "ecmascript", "es6"),
    "TypeScript": (), "C++": ("cpp",), "C#": ("c sharp", "csharp"), "Ruby": (), "PHP": (), "Swift": (),
    "Kotlin": (), "Rust": (), "Scala": (), "Perl": (), "MATLAB": (), "Dart": (), "Elixir": (),
    "Go": ("golang",), "R": (), "C": (), "SQL": (), "Bash": ("shell scripting", "shell script"),
    "PowerShell": (), "HTML": ("html5",), "CSS": ("css3",), "Sass": ("scss",),
    # frontend
    "React": ("react.js", "reactjs"), "Next.js": ("nextjs", "next js"), "Vue.js": ("vue", "vuejs"),
    "Angular": ("angularjs",), "Svelte": (), "Redux": (), "Tailwind CSS": ("tailwind", "tailwindcss"),
    "Bootstrap": (), "jQuery": (), "Webpack": (), "Vite": (), "React Native": (), "Flutter": (),
    "Three.js": ("threejs",), "WebGL": (),
    # backend
    "Node.js": ("node", "nodejs", "node js"), "Express": ("express.js", "expressjs"), "NestJS": ("nest.js",),
    "Django": (), "Flask": (), "FastAPI": ("fast api",), "Spring Boot": ("springboot",), "Spring": (),
    "Ruby on Rails": ("rails",), "Laravel": (), "ASP.NET": ("asp.net core",), ".NET": ("dotnet", ".net core"),
    "GraphQL": (), "REST APIs": ("rest api", "restful", "restful api", "restful apis"), "gRPC": (),
    "Microservices": ("microservice",), "WebSockets": ("websocket",),
    # data stores
    "PostgreSQL": ("postgres",), "MySQL": (), "MongoDB": ("mongo",), "Redis": (), "SQLite": (), "Oracle": (),
    "SQL Server": ("mssql", "microsoft sql server"), "Elasticsearch": ("elastic search",), "Cassandra": (),
    "DynamoDB": (), "Snowflake": (), "BigQuery": ("big query",), "Redshift": (), "Neo4j": (),
    "ClickHouse": (), "Supabase": (), "Firebase": (),
    # cloud and operations
    "AWS": ("amazon web services",), "Azure": ("microsoft azure",), "Google Cloud": ("gcp", "google cloud platform"),
    "Docker": (), "Kubernetes": ("k8s",), "Terraform": (), "Ansible": (), "Helm": (), "Jenkins": (),
    "GitHub Actions": (), "GitLab CI": ("gitlab ci/cd",), "CI/CD": ("ci cd", "continuous integration"),
    "Linux": ("unix",), "Nginx": (), "Prometheus": (), "Grafana": (), "Datadog": (), "Splunk": (),
    "Git": (), "Kafka": ("apache kafka",), "RabbitMQ": (), "Celery": (), "Serverless": (),
    "Networking": ("tcp/ip",), "DevOps": (), "Site Reliability Engineering": ("sre",),
    # data and machine learning
    "Machine Learning": ("ml",), "Deep Learning": (), "NLP": ("natural language processing",),
    "Computer Vision": (), "PyTorch": (), "TensorFlow": (), "Keras": (), "scikit-learn": ("sklearn", "scikit learn"),
    "Pandas": (), "NumPy": (), "Spark": ("apache spark", "pyspark"), "Hadoop": (), "Airflow": ("apache airflow",),
    "dbt": (), "ETL": ("elt",), "Data Analysis": ("data analytics",), "Data Modeling": ("data modelling",),
    "Data Engineering": (), "Data Visualization": ("data visualisation",), "Statistics": ("statistical analysis",),
    "Tableau": (), "Power BI": ("powerbi",), "Looker": (), "Excel": ("microsoft excel", "ms excel"),
    "LLMs": ("llm", "large language models", "large language model"), "Generative AI": ("genai", "gen ai"),
    "LangChain": (), "LangGraph": (), "RAG": ("retrieval augmented generation", "retrieval-augmented generation"),
    "Prompt Engineering": (), "MLOps": (), "Hugging Face": ("huggingface",), "Vector Databases": ("vector database",),
    "Model Context Protocol": ("mcp",), "A/B Testing": ("ab testing",),
    # quality and security
    "Unit Testing": ("unit tests",), "Test Automation": ("automated testing", "automation testing"),
    "Selenium": (), "Cypress": (), "Playwright": (), "Jest": (), "pytest": (), "JUnit": (), "Postman": (),
    "Cybersecurity": ("information security", "infosec", "cyber security"), "Penetration Testing": ("pentesting",),
    "OAuth": ("oauth2", "oauth 2.0"), "SIEM": (), "Cryptography": (),
    # design and product
    "Figma": (), "Adobe XD": (), "Photoshop": ("adobe photoshop",), "Illustrator": ("adobe illustrator",),
    "UI Design": ("user interface design",), "UX Design": ("user experience design",), "UX Research": ("user research",),
    "Design Systems": ("design system",), "Wireframing": ("wireframes",), "Prototyping": (),
    "Product Management": (), "Product Strategy": (), "Roadmapping": ("product roadmap",),
    "Agile": (), "Scrum": (), "Jira": (), "Confluence": (), "Project Management": (), "PMP": (),
    "Stakeholder Management": (), "Technical Writing": (), "System Design": ("systems design",),
    "Distributed Systems": (), "Data Structures": ("data structures and algorithms", "dsa"), "Algorithms": (),
    "Object-Oriented Programming": ("oop", "object oriented programming"),
    # business
    "SEO": ("search engine optimization",), "SEM": (), "Google Analytics": (), "Google Ads": (),
    "Content Marketing": (), "Social Media Marketing": (), "Email Marketing": (), "Copywriting": (),
    "HubSpot": (), "Salesforce": (), "CRM": (), "Account Management": (), "Business Development": (),
    "Lead Generation": (), "Negotiation": (), "Customer Success": (), "Customer Support": (),
    "Financial Modeling": ("financial modelling",), "Financial Analysis": (), "Accounting": (), "Bookkeeping": (),
    "SAP": (), "QuickBooks": (), "Payroll": (), "Recruiting": ("talent acquisition",), "Supply Chain": (),
    "Operations Management": (), "Risk Management": (), "Compliance": (), "Auditing": (),
    # engineering
    "AutoCAD": (), "SolidWorks": (), "Embedded Systems": ("embedded software",), "Arduino": (), "IoT": (),
    "PLC": (), "Verilog": (), "VHDL": (), "ROS": (), "Blockchain": (), "Solidity": (), "Unity": (),
    "Unreal Engine": (),
}  # fmt: skip

# Ordinary words too: count them only in the exact case given and in a technical context.
_CASE_SENSITIVE = {"Go", "R", "C", "Express", "Spring", "Swift", "Rust", "Unity", "Excel", "Oracle", "Dart",
                   "Helm", "Looker", "Spark", "Jest", "ROS", "SEM", "PLC", "Vite", "Illustrator", "Keras"}  # fmt: skip
_LETTER_LANGUAGES = {"Go", "R", "C"}


@lru_cache
def _alias_index() -> dict[str, str]:
    index = {}
    for name, aliases in SKILLS.items():
        for alias in (name, *aliases):
            index[alias.lower()] = name
    return index


@lru_cache
def _pattern() -> re.Pattern:
    aliases = [a for a in _alias_index() if _alias_index()[a] not in _CASE_SENSITIVE or a.lower() not in
               {c.lower() for c in _CASE_SENSITIVE}]  # fmt: skip
    body = "|".join(re.escape(a) for a in sorted(aliases, key=len, reverse=True))
    return re.compile(rf"(?<![\w.+#-])(?:{body})(?![\w+#]|\.\w)", re.IGNORECASE)


@lru_cache
def _exact_pattern() -> re.Pattern:
    names = sorted(_CASE_SENSITIVE - _LETTER_LANGUAGES, key=len, reverse=True)
    return re.compile(rf"(?<![\w.+#-])(?:{'|'.join(map(re.escape, names))})(?![\w+#-]| (?:at|in|your)\b)")


# "Go", "R" and "C" count only where a list or sentence makes them a language: "Go, Java", "Python/R", "in Go."
_LIST_PATTERN = re.compile(
    r"(?<![\w.+#&'’-])(Go|R|C)(?=\s?[,/)]|\s+(?:and|or)\s+[A-Z])"
    r"|(?:(?<=\bin )|(?<=\band )|(?<=\bor )|(?<=, )|(?<=/)|(?<=^- ))(Go|R|C)(?=\s?[.;)]?(?:\s|$))",
    re.MULTILINE,
)


def canonical_skill(name: str) -> str:
    """Known spellings map to one name; unknown skills are kept as typed."""
    cleaned = " ".join(name.split())
    return _alias_index().get(cleaned.lower(), cleaned)


def extract_skills(text: str) -> list[str]:
    """Known skills mentioned in `text`, in order of first appearance."""
    found: dict[str, int] = {}
    for match in _pattern().finditer(text):
        name = _alias_index()[match.group().lower()]
        found.setdefault(name, match.start())
    for match in _exact_pattern().finditer(text):
        found.setdefault(canonical_skill(match.group()), match.start())
    for match in _LIST_PATTERN.finditer(text):
        found.setdefault(match.group(1) or match.group(2), match.start())
    return sorted(found, key=found.get)
