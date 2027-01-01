"""Maintenance commands.

python -m app.cli migrate                      create or update all tables
python -m app.cli create-admin EMAIL NAME      create an administrator (asks for the password)
python -m app.cli make-admin EMAIL             promote an existing user
"""

import argparse
import getpass
import os
import sys

from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import BACKEND_DIR
from app.core.db import session_scope
from app.core.errors import AppError
from app.models import Role, User
from app.schemas.accounts import RegisterIn
from app.services import accounts


def migrate() -> None:
    from alembic import command
    from alembic.config import Config

    from app.agents.runner import setup_checkpoints

    command.upgrade(Config(BACKEND_DIR / "alembic.ini"), "head")
    setup_checkpoints()
    print("Database is up to date")


def create_admin(email: str, name: str) -> None:
    password = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Password: ")
    try:
        data = RegisterIn(email=email, full_name=name, password=password)
    except ValidationError as exc:
        sys.exit("; ".join(f"{e['loc'][0]}: {e['msg']}" for e in exc.errors(include_input=False)))
    with session_scope() as db:
        accounts.create_user(db, data.email, data.password, data.full_name, Role.ADMIN)
    print(f"Created administrator {data.email}")


def make_admin(email: str) -> None:
    with session_scope() as db:
        user = db.scalar(select(User).where(User.email == email.lower()))
        if user is None:
            sys.exit("No such user")
        user.role = Role.ADMIN
    print(f"{email} is now an administrator")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate")
    create = commands.add_parser("create-admin")
    create.add_argument("email")
    create.add_argument("name")
    commands.add_parser("make-admin").add_argument("email")
    args = parser.parse_args()
    try:
        if args.command == "migrate":
            migrate()
        elif args.command == "create-admin":
            create_admin(args.email, args.name)
        else:
            make_admin(args.email)
    except AppError as exc:
        sys.exit(exc.message)


if __name__ == "__main__":
    main()
