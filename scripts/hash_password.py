#!/usr/bin/env python3
"""Prompt for a password and print a bcrypt hash for st.secrets."""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lead_desk.auth import hash_password


def main() -> int:
    password = getpass.getpass("Password: ")
    confirm = getpass.getpass("Confirm: ")
    if password != confirm:
        sys.stderr.write("Passwords do not match.\n")
        return 1
    if len(password) < 10:
        sys.stderr.write("Use at least 10 characters.\n")
        return 1
    sys.stdout.write(hash_password(password) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
