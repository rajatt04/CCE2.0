#!/usr/bin/env python3
"""
Create or update a login user in MongoDB.

Target database: cce2_0  (override with --db or MONGODB_DB)
Collection:      users   - one document per login ({email, name, salt,
                           password_hash, created_at, updated_at})

Passwords are stored salted + hashed with PBKDF2-HMAC-SHA256
(600,000 iterations) — never in plain text. The operation is idempotent:
re-running with the same email updates the password.

Credentials for MongoDB are read from atlas-credentials.env in the project
root, or from environment variables (MONGODB_URI, MONGODB_DB).

Usage:
    python scripts/create_users.py --email in34surat@ecgc.in --password '***'
    python scripts/create_users.py --email in24surat@ecgc.in --password '***' --name Devansh
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus, unquote, urlsplit, urlunsplit

from pymongo import ASCENDING, MongoClient

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV = ROOT / "atlas-credentials.env"
ITERATIONS = 600_000


def load_env(path: Path) -> dict[str, str]:
    """Read KEY = "value" lines from an env file, without overwriting real env vars."""
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.match(r"\s*([A-Za-z_]\w*)\s*=\s*(.*?)\s*$", line)
            if not match:
                continue
            key, value = match.group(1), match.group(2).strip().strip('"').strip("'")
            values[key] = value
    for key in ("MONGODB_URI", "MONGODB_DB"):
        if os.environ.get(key):
            values[key] = os.environ[key]
    return values


def safe_uri(raw_uri: str) -> str:
    """Re-encode username/password so special characters (e.g. @) work."""
    parts = urlsplit(raw_uri)
    if not parts.hostname:
        raise ValueError("MONGODB_URI has no host")
    user = quote_plus(unquote(parts.username or ""))
    password = quote_plus(unquote(parts.password or ""))
    netloc = f"{user}:{password}@{parts.hostname}"
    if parts.port:
        netloc += f":{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def hash_password(password: str) -> tuple[str, str]:
    """Return (salt_hex, hash_hex) using PBKDF2-HMAC-SHA256."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return salt.hex(), digest.hex()


def main() -> int:
    parser = argparse.ArgumentParser(description="Create/update a CCE 2.0 login user.")
    parser.add_argument("--email", required=True, help="login email (stored lowercased)")
    parser.add_argument("--password", required=True, help="plain password (hashed before storing)")
    parser.add_argument("--name", default=None, help="display name (default: email prefix)")
    parser.add_argument("--db", default=None, help="database name (default cce2_0)")
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV, help="env file path")
    args = parser.parse_args()

    email = args.email.strip().lower()
    if "@" not in email:
        print("ERROR: --email must look like an email address")
        return 1
    name = args.name or email.split("@")[0]

    env = load_env(args.env)
    uri = env.get("MONGODB_URI", "").strip()
    if not uri:
        print("ERROR: MONGODB_URI not found in env file or environment")
        return 1
    database_name = args.db or env.get("MONGODB_DB") or "cce2_0"

    client = MongoClient(safe_uri(uri), serverSelectionTimeoutMS=20000)
    try:
        client.admin.command("ping")
    except Exception as error:
        print(f"ERROR: cannot connect to MongoDB: {error}")
        return 2

    users = client[database_name]["users"]
    users.create_index([("email", ASCENDING)], unique=True)

    salt_hex, hash_hex = hash_password(args.password)
    now = datetime.now(timezone.utc).isoformat()
    result = users.update_one(
        {"email": email},
        {
            "$set": {
                "email": email,
                "name": name,
                "salt": salt_hex,
                "password_hash": hash_hex,
                "iterations": ITERATIONS,
                "updated_at": now,
            },
            "$setOnInsert": {"created_at": now},
        },
        upsert=True,
    )
    action = "updated" if result.matched_count else "created"
    total = users.count_documents({})
    print(f"user {action}: {email} (name: {name}) | database: {database_name} | total users: {total}")
    client.close()
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
