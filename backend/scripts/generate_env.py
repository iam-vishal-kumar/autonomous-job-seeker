"""Create .env in the repository root with fresh random secrets. Never overwrites an existing file."""

import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    target = ROOT / ".env"
    if target.exists():
        print(f"{target} already exists; leaving it unchanged.")
        return 0
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    text = re.sub(r"change-me[\w-]*", lambda _: secrets.token_urlsafe(48), text)
    target.write_text(text, encoding="utf-8")
    print(f"Wrote {target} with generated secrets.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
