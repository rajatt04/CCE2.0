"""
CCE 2.0 web app.

FastAPI + Jinja server that reads papers/questions from MongoDB (`cce2_0`)
and serves:
    /                  landing page
    /papers            paper browser
    /paper/{number}    timed test player
    /api/papers        paper summaries
    /api/papers/{n}    full paper (answers stripped)
    /api/papers/{n}/submit   server-side scoring + review
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote_plus, unquote, urlsplit, urlunsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from pymongo import MongoClient
from pymongo.collection import Collection
from starlette.middleware.gzip import GZipMiddleware

WEB_DIR = Path(__file__).resolve().parent
ROOT_DIR = WEB_DIR.parent
ENV_FILE = ROOT_DIR / "atlas-credentials.env"

DATABASE_NAME = os.environ.get("MONGODB_DB", "cce2_0")


def _duration_seconds() -> int:
    """Exam duration; defaults to 2 hours, override with EXAM_DURATION_SECONDS."""
    raw = os.environ.get("EXAM_DURATION_SECONDS", "")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 120 * 60
    return value if value > 0 else 120 * 60


DURATION_SECONDS = _duration_seconds()
ANSWER_FIELDS = (
    "answer_index",
    "answer_index_gu",
    "answer_letter",
    "answer_letter_gu",
    "answer_text",
    "answer_text_gu",
    "answer_mismatch",
)

# ---------------------------------------------------------------------------
# MongoDB
# ---------------------------------------------------------------------------


def _load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.match(r"\s*([A-Za-z_]\w*)\s*=\s*(.*?)\s*$", line)
            if not match:
                continue
            key = match.group(1)
            value = match.group(2).strip().strip('"').strip("'").strip()
            values[key] = value
    for key in ("MONGODB_URI", "MONGODB_DB"):
        if os.environ.get(key):
            values[key] = os.environ[key]
    return values


def _safe_uri(raw_uri: str) -> str:
    parts = urlsplit(raw_uri)
    if not parts.hostname:
        raise RuntimeError("MONGODB_URI has no host")
    user = quote_plus(unquote(parts.username or ""))
    password = quote_plus(unquote(parts.password or ""))
    netloc = f"{user}:{password}@{parts.hostname}"
    if parts.port:
        netloc += f":{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


_env = _load_env(ENV_FILE)
if not _env.get("MONGODB_URI"):
    raise RuntimeError(
        "MONGODB_URI not found. Add it to atlas-credentials.env or set the env var."
    )

_client: MongoClient | None = None


def db():
    global _client
    if _client is None:
        _client = MongoClient(_safe_uri(_env["MONGODB_URI"]), serverSelectionTimeoutMS=15000)
    return _client[DATABASE_NAME]


def papers_col() -> Collection:
    return db()["papers"]


def questions_col() -> Collection:
    return db()["questions"]


def users_col() -> Collection:
    return db()["users"]


# ---------------------------------------------------------------------------
# Auth (stdlib only: PBKDF2 password check + HMAC-signed session cookie)
# ---------------------------------------------------------------------------

SESSION_SECRET = os.environ.get("SESSION_SECRET", "cce2.0-dev-secret-change-me")
SESSION_COOKIE = "cce_session"
SESSION_MAX_AGE = 7 * 24 * 60 * 60  # 7 days


def _sign(payload: str) -> str:
    return hmac.new(
        SESSION_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def make_session_token(email: str) -> str:
    expiry = int(time.time()) + SESSION_MAX_AGE
    payload = f"{email}|{expiry}"
    encoded = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    return f"{encoded}.{_sign(payload)}"


def read_session_email(token: str | None) -> str | None:
    if not token or "." not in token:
        return None
    encoded, signature = token.rsplit(".", 1)
    try:
        payload = base64.urlsafe_b64decode(encoded.encode("ascii")).decode("utf-8")
        email, expiry = payload.rsplit("|", 1)
        if int(expiry) < int(time.time()):
            return None
    except Exception:
        return None
    if not hmac.compare_digest(signature, _sign(payload)):
        return None
    return email


def get_current_user(request: Request) -> dict[str, Any] | None:
    email = read_session_email(request.cookies.get(SESSION_COOKIE))
    if not email:
        return None
    try:
        user = users_col().find_one({"email": email}, {"_id": 0, "email": 1, "name": 1})
    except Exception:
        return None
    if not user:
        return None
    return {"email": user["email"], "name": user.get("name") or user["email"].split("@")[0]}


def authenticate(email: str, password: str) -> dict[str, Any] | None:
    email = email.strip().lower()
    try:
        user = users_col().find_one({"email": email})
    except Exception:
        return None
    if not user or user.get("status") == "disabled":
        return None
    salt = bytes.fromhex(user["salt"])
    iterations = int(user.get("iterations", 600_000))
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations).hex()
    if not hmac.compare_digest(candidate, user["password_hash"]):
        return None
    return {"email": user["email"], "name": user.get("name") or email.split("@")[0]}


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(title="CCE 2.0", docs_url=None, redoc_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
templates = Jinja2Templates(directory=WEB_DIR / "templates")

_stats_cache: dict[str, Any] = {"at": 0.0, "value": None}


def get_stats() -> dict[str, Any]:
    now = time.time()
    if _stats_cache["value"] is not None and now - _stats_cache["at"] < 60:
        return _stats_cache["value"]

    questions = questions_col()
    value = {
        "papers": papers_col().count_documents({}),
        "questions": questions.count_documents({}),
        "bilingual": questions.count_documents({"languages": {"$size": 2}}),
        "active": questions.count_documents({"status": "active"}),
        "ignored": questions.count_documents({"status": "ignored"}),
    }
    _stats_cache.update(at=now, value=value)
    return value


def get_paper_summary(number: int) -> dict[str, Any] | None:
    return papers_col().find_one({"paper": number}, {"_id": 0})


def require_paper(number: int) -> dict[str, Any]:
    try:
        paper = get_paper_summary(number)
    except Exception as exc:  # MongoDB unreachable / auth failure
        raise HTTPException(
            status_code=503, detail="The question bank is unavailable. Please try again."
        ) from exc
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    return paper


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    try:
        stats = get_stats()
    except Exception:
        stats = None
    return templates.TemplateResponse(
        request=request,
        name="home.html",
        context={
            "active_page": "home",
            "stats": stats,
            "current_user": get_current_user(request),
        },
    )


@app.get("/papers", response_class=HTMLResponse)
def papers_page(request: Request):
    if not get_current_user(request):
        return RedirectResponse("/login", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="papers.html",
        context={"active_page": "papers", "current_user": get_current_user(request)},
    )


@app.get("/paper/{number}", response_class=HTMLResponse)
def test_page(request: Request, number: int):
    if not get_current_user(request):
        return RedirectResponse("/login", status_code=302)
    paper = require_paper(number)
    return templates.TemplateResponse(
        request=request,
        name="test.html",
        context={
            "paper": paper,
            "duration_seconds": DURATION_SECONDS,
            "active_page": "papers",
            "current_user": get_current_user(request),
        },
    )


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if get_current_user(request):
        return RedirectResponse("/papers", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"active_page": "", "current_user": None, "error": None},
    )


@app.post("/login")
async def login_submit(request: Request):
    form = parse_qs((await request.body()).decode("utf-8"))
    email = form.get("email", [""])[0]
    password = form.get("password", [""])[0]
    user = authenticate(email, password)
    if not user:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={
                "active_page": "",
                "current_user": None,
                "error": "Invalid email or password. Please try again.",
            },
            status_code=401,
        )
    response = RedirectResponse("/papers", status_code=303)
    response.set_cookie(
        SESSION_COOKIE,
        make_session_token(user["email"]),
        max_age=SESSION_MAX_AGE,
        path="/",
        httponly=True,
        samesite="lax",
    )
    return response


@app.post("/logout")
def logout():
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    wants_html = "text/html" in request.headers.get("accept", "")
    if wants_html:
        return templates.TemplateResponse(
            request=request,
            name="error.html",
            context={
                "active_page": "",
                "status": exc.status_code,
                "message": exc.detail,
                "current_user": get_current_user(request),
            },
            status_code=exc.status_code,
        )
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
    )


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health():
    db().client.admin.command("ping")
    return {"ok": True, "database": DATABASE_NAME}


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots():
    return "User-agent: *\nAllow: /\nDisallow: /api/\n"


@app.get("/api/papers")
def api_papers():
    docs = list(papers_col().find({}, {"_id": 0}).sort("paper", 1))
    return {
        "papers": docs,
        "durationSeconds": DURATION_SECONDS,
        "total": len(docs),
    }


@app.get("/api/papers/{number}")
def api_paper(number: int):
    paper = require_paper(number)

    projection = {"_id": 0}
    for field in ANSWER_FIELDS:
        projection[field] = 0

    questions = list(
        questions_col().find({"paper": number}, projection).sort("number", 1)
    )

    by_section: dict[str, list[dict[str, Any]]] = {}
    for question in questions:
        by_section.setdefault(question.get("section") or "Other", []).append(question)

    sections = []
    for section in paper.get("sections", []):
        sections.append(
            {
                "name": section["name"],
                "marks": section["marks"],
                "question_count": section["question_count"],
                "questions": by_section.get(section["name"], []),
            }
        )

    return {
        "paper": paper["paper"],
        "exam": paper.get("exam"),
        "tier": paper.get("tier"),
        "languages": paper.get("languages", ["en", "gu"]),
        "totalQuestions": paper.get("total_questions", len(questions)),
        "activeQuestions": paper.get("active_questions", len(questions)),
        "ignoredQuestions": paper.get("ignored_questions", 0),
        "durationSeconds": DURATION_SECONDS,
        "sections": sections,
    }


class SubmitPayload(BaseModel):
    answers: dict[str, int] = Field(default_factory=dict)
    marked: list[str] = Field(default_factory=list)
    elapsed_seconds: int | None = None


@app.post("/api/papers/{number}/submit")
def submit_paper(number: int, payload: SubmitPayload):
    require_paper(number)

    questions = list(questions_col().find({"paper": number}).sort("number", 1))

    review: dict[str, dict[str, Any]] = {}
    sections: list[dict[str, Any]] = []
    section_index: dict[str, dict[str, Any]] = {}
    totals = {"score": 0, "total": 0, "attempted": 0, "correct": 0, "wrong": 0, "unattempted": 0}

    for question in questions:
        qid = question["question_id"]
        section_name = question.get("section") or "Other"
        if section_name not in section_index:
            entry = {
                "name": section_name,
                "total": 0,
                "correct": 0,
                "wrong": 0,
                "unattempted": 0,
                "score": 0,
            }
            section_index[section_name] = entry
            sections.append(entry)
        section = section_index[section_name]

        scored = (
            question.get("status") == "active"
            and isinstance(question.get("answer_index"), int)
        )

        chosen_raw = payload.answers.get(qid)
        chosen = chosen_raw if isinstance(chosen_raw, int) and 0 <= chosen_raw <= 3 else None

        if not scored:
            review[qid] = {"scored": False, "correct": None, "chosen": chosen}
            continue

        correct = question["answer_index"]
        totals["total"] += 1
        section["total"] += 1

        if chosen is None:
            totals["unattempted"] += 1
            section["unattempted"] += 1
        else:
            totals["attempted"] += 1
            if chosen == correct:
                totals["correct"] += 1
                totals["score"] += 1
                section["correct"] += 1
                section["score"] += 1
            else:
                totals["wrong"] += 1
                section["wrong"] += 1

        review[qid] = {"scored": True, "correct": correct, "chosen": chosen}

    accuracy = round(totals["correct"] * 100 / totals["attempted"], 1) if totals["attempted"] else 0.0
    totals["accuracy"] = accuracy

    return {
        "paper": number,
        "elapsedSeconds": payload.elapsed_seconds,
        "result": {**totals, "sections": sections},
        "review": review,
    }
