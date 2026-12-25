"""
Todo: use argparse.
"""

import getpass
import sys

from src.auth.constants import UserType
from src.auth.models import User
from src.auth.utils import hash_password
from src.database import SessionLocal


def _prompt_username() -> str:
    while True:
        username = input("Enter admin username: ").strip()
        if username:
            return username
        print("Username must not be empty.", file=sys.stderr)


def _prompt_password() -> str:
    while True:
        password = getpass.getpass("Enter admin password: ")
        if not password:
            print("Password must not be empty.", file=sys.stderr)
            continue
        confirm = getpass.getpass("Confirm admin password: ")
        if password != confirm:
            print("Passwords do not match. Please try again.", file=sys.stderr)
            continue
        return password


def main() -> None:
    try:
        username = _prompt_username()
        password = _prompt_password()
    except EOFError, KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        sys.exit(1)

    with SessionLocal() as db:
        admin_user = User(user_name=username, user_type=UserType.ADMIN, user_hashed_password=hash_password(password))
        db.add(admin_user)
        db.commit()
        print(f"Admin user '{username}' created successfully.")


if __name__ == "__main__":
    main()
