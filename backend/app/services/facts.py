"""Checks generated text against what the candidate actually told us.

The prompt asks Gemini not to invent anything. This is the part that does not rely on asking.
"""

import json
import re

from app.services.skills_taxonomy import extract_skills

_NUMBER = re.compile(r"\d[\d,.]*")
_WORD_NUMBERS = {"two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
                 "nine": "9", "ten": "10", "dozen": "12", "hundred": "100", "thousand": "1000", "million": "1000000"}  # fmt: skip


def _numbers(text: str) -> set[str]:
    found = {n.replace(",", "").rstrip(".") for n in _NUMBER.findall(text)}
    return found | {
        digits for word, digits in _WORD_NUMBERS.items() if re.search(rf"\b{word}\b", text, re.IGNORECASE)
    }


def fact_text(data) -> str:
    """The readable content of nested data. Ids are left out: their digits would vouch for made-up numbers."""

    def strip(value):
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items() if k != "id" and not k.endswith("_id")}
        return [strip(v) for v in value] if isinstance(value, list) else value

    return json.dumps(strip(data), ensure_ascii=False, default=str)


def unsupported(text: str, source: str, extra_skills: list[str] | None = None) -> list[str]:
    """Numbers and known skills in `text` that appear nowhere in `source`."""
    allowed_skills = {s.lower() for s in extract_skills(source)} | {s.lower() for s in extra_skills or []}
    problems = sorted(_numbers(text) - _numbers(source))
    return problems + [s for s in extract_skills(text) if s.lower() not in allowed_skills]


def appears_in(value: str, source: str) -> bool:
    """Whether `value` occurs in `source`, ignoring case, spacing and punctuation."""

    def squash(text: str) -> str:
        return re.sub(r"[\W_]+", "", text.lower())

    return bool(squash(value)) and squash(value) in squash(source)
