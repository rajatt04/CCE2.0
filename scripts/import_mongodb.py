#!/usr/bin/env python3
"""
Import the extracted CCE paper JSON files into MongoDB.

Target database: cce2_0  (override with --db or MONGODB_DB)

Collections:
    papers     - one document per paper (metadata + section summary)
    questions  - one document per question (all 6,000, with `paper` field)

The import is idempotent: documents are upserted by (paper, question_id),
and stale documents for removed questions are deleted.

Credentials are read from atlas-credentials.env in the project root, or from
environment variables (MONGODB_URI, MONGODB_DB).

Usage:
    python scripts/import_mongodb.py
    python scripts/import_mongodb.py --db cce2_0
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import quote_plus, unquote, urlsplit, urlunsplit

from pymongo import ASCENDING, MongoClient, ReplaceOne

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DEFAULT_ENV = ROOT / "atlas-credentials.env"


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
    for key in ("MONGODB_URI", "MONGODB_DB", "MONGODB_USERNAME", "MONGODB_PASSWORD"):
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


def load_papers() -> list[dict]:
    papers = []
    for path in sorted(DATA.glob("paper_*.json"), key=lambda p: int(p.stem.split("_")[1])):
        papers.append(json.loads(path.read_text(encoding="utf-8")))
    return papers


def paper_summary(paper: dict) -> dict:
    questions = [q for s in paper["sections"] for q in s["questions"]]
    return {
        "paper": paper["paper"],
        "source": paper["source"],
        "exam": paper["exam"],
        "tier": paper["tier"],
        "languages": paper["languages"],
        "total_questions": paper["total_questions"],
        "total_marks": paper["total_marks"],
        "bilingual_questions": paper["bilingual_questions"],
        "active_questions": sum(q["status"] == "active" for q in questions),
        "ignored_questions": sum(q["status"] == "ignored" for q in questions),
        "answer_mismatches": sum(q["answer_mismatch"] for q in questions),
        "image_count": sum(
            len(q["question_images"])
            + sum(len(group) for group in q["option_images"])
            + len(q["question_images_gu"])
            + sum(len(group) for group in q["option_images_gu"])
            for q in questions
        ),
        "sections": [
            {
                "name": section["name"],
                "marks": section["marks"],
                "question_count": section["question_count"],
            }
            for section in paper["sections"]
        ],
    }


def question_docs(paper: dict) -> list[dict]:
    documents = []
    for section in paper["sections"]:
        for question in section["questions"]:
            document = dict(question)
            document["paper"] = paper["paper"]
            documents.append(document)
    return documents


def main() -> int:
    parser = argparse.ArgumentParser(description="Import CCE papers into MongoDB.")
    parser.add_argument("--db", default=None, help="database name (default cce2_0)")
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV, help="env file path")
    args = parser.parse_args()

    env = load_env(args.env)
    uri = env.get("MONGODB_URI", "").strip()
    if not uri:
        print("ERROR: MONGODB_URI not found in env file or environment")
        return 1

    database_name = args.db or env.get("MONGODB_DB") or "cce2_0"
    papers = load_papers()
    if not papers:
        print("ERROR: no data/paper_*.json files found")
        return 1

    client = MongoClient(safe_uri(uri), serverSelectionTimeoutMS=20000)
    try:
        client.admin.command("ping")
    except Exception as error:
        print(f"ERROR: cannot connect to MongoDB: {error}")
        return 2

    db = client[database_name]
    papers_collection = db["papers"]
    questions_collection = db["questions"]

    print(f"database: {database_name} | papers: {len(papers)}")

    papers_collection.create_index([("paper", ASCENDING)], unique=True)
    questions_collection.create_index(
        [("paper", ASCENDING), ("question_id", ASCENDING)], unique=True
    )
    questions_collection.create_index(
        [("paper", ASCENDING), ("section", ASCENDING), ("number", ASCENDING)]
    )
    questions_collection.create_index([("section", ASCENDING)])
    questions_collection.create_index([("status", ASCENDING)])

    paper_numbers = []
    question_count = 0
    for paper in papers:
        number = paper["paper"]
        paper_numbers.append(number)

        papers_collection.replace_one(
            {"paper": number}, paper_summary(paper), upsert=True
        )

        docs = question_docs(paper)
        operations = [
            ReplaceOne(
                {"paper": number, "question_id": document["question_id"]},
                document,
                upsert=True,
            )
            for document in docs
        ]
        for start in range(0, len(operations), 500):
            questions_collection.bulk_write(
                operations[start:start + 500], ordered=False
            )

        # Remove questions that no longer exist in the JSON for this paper.
        question_ids = [document["question_id"] for document in docs]
        questions_collection.delete_many(
            {"paper": number, "question_id": {"$nin": question_ids}}
        )
        question_count += len(docs)
        print(f"  paper {number:>2}: {len(docs)} questions")

    # Remove papers/questions that are no longer present at all.
    papers_collection.delete_many({"paper": {"$nin": paper_numbers}})
    questions_collection.delete_many({"paper": {"$nin": paper_numbers}})

    # Verification.
    stored_papers = papers_collection.count_documents({})
    stored_questions = questions_collection.count_documents({})
    bilingual = questions_collection.count_documents({"languages": {"$size": 2}})
    active = questions_collection.count_documents({"status": "active"})
    ignored = questions_collection.count_documents({"status": "ignored"})

    per_paper = list(
        questions_collection.aggregate(
            [
                {"$group": {"_id": "$paper", "count": {"$sum": 1}}},
                {"$sort": {"_id": 1}},
            ]
        )
    )
    bad_papers = [row for row in per_paper if row["count"] != 150]

    print("\n--- verification ---")
    print(f"papers:             {stored_papers}")
    print(f"questions:          {stored_questions}")
    print(f"bilingual:          {bilingual}")
    print(f"active / ignored:   {active} / {ignored}")
    print(f"papers != 150 Qs:   {len(bad_papers)}")
    print(f"collections:        {sorted(db.list_collection_names())}")

    sample = questions_collection.find_one(
        {"paper": 1, "number": 1}, {"_id": 0, "question": 1, "options": 1, "answer_letter": 1}
    )
    print(f"sample Q1/P1:       {sample}")

    ok = (
        stored_papers == 40
        and stored_questions == 6000
        and bilingual == 4800
        and not bad_papers
    )
    print("\nRESULT:", "OK" if ok else "MISMATCH")
    client.close()
    return 0 if ok else 3


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
