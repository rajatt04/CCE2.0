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
import html
import os
import re
import secrets
import smtplib
import time
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote_plus, unquote, urlsplit, urlunsplit

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from bson import ObjectId
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError
from pymongo.collection import Collection
from starlette.concurrency import run_in_threadpool
from starlette.middleware.gzip import GZipMiddleware

from web.ca_notes import CA_PAPER, CA_SECTION, load_ca_documents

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
        user = users_col().find_one(
            {"email": email},
            {"_id": 0, "email": 1, "name": 1, "has_profile_image": 1, "profile_image_url": 1},
        )
    except Exception:
        return None
    if not user:
        return None
    image_url = user.get("profile_image_url") or ""
    return {
        "email": user["email"],
        "name": user.get("name") or user["email"].split("@")[0],
        "has_profile_image": bool(image_url or user.get("has_profile_image")),
        "profile_image_url": image_url,
    }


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


def login_logs_col() -> Collection:
    return db()["login_logs"]


def attempts_col() -> Collection:
    return db()["attempts"]


IST = timezone(timedelta(hours=5, minutes=30))


def format_time(value: Any) -> str:
    """Format a stored datetime (or ISO string) in IST for display."""
    if value is None:
        return "—"
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(IST).strftime("%d %b %Y, %I:%M %p") + " IST"


def format_date_and_time(value: Any) -> tuple[str, str]:
    """Split a stored datetime into (date, time) display strings in IST."""
    if value is None:
        return "—", "—"
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value, "—"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    local = value.astimezone(IST)
    return local.strftime("%d %b %Y"), local.strftime("%I:%M %p") + " IST"


def format_duration(seconds: Any) -> str:
    if seconds is None:
        return "—"
    seconds = int(seconds)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes}m {secs}s"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return "unknown"


def record_event(request: Request, email: str, event: str, success: bool) -> None:
    """Append-only audit log. Login history is never deletable from the app."""
    try:
        login_logs_col().insert_one(
            {
                "email": email.strip().lower(),
                "event": event,
                "success": bool(success),
                "ip": client_ip(request),
                "user_agent": request.headers.get("user-agent", "")[:300],
                "logged_in_at": datetime.now(timezone.utc),
            }
        )
    except Exception:
        pass


def password_resets_col() -> Collection:
    return db()["password_resets"]


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _valid_reset_doc(token: str) -> dict[str, Any] | None:
    if not token:
        return None
    try:
        doc = password_resets_col().find_one({"token_hash": _hash_token(token)})
    except Exception:
        return None
    if not doc or doc.get("used"):
        return None
    expires = doc.get("expires_at")
    if expires is None:
        return None
    if getattr(expires, "tzinfo", None) is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= datetime.now(timezone.utc):
        return None
    return doc


def send_reset_email(to_email: str, reset_url: str) -> bool:
    """Send a reset link when SMTP_* env vars are configured.

    Without SMTP config the token is still stored (single-use, 30-min expiry)
    but no email leaves the server. Returns True when a message was sent.
    """
    host = os.environ.get("SMTP_HOST") or _env.get("SMTP_HOST", "")
    if not host:
        return False
    user = os.environ.get("SMTP_USER") or _env.get("SMTP_USER", "")
    password = os.environ.get("SMTP_PASSWORD") or _env.get("SMTP_PASSWORD", "")
    sender = os.environ.get("SMTP_FROM") or _env.get("SMTP_FROM", "") or user
    port = int(os.environ.get("SMTP_PORT") or _env.get("SMTP_PORT", "587"))
    message = EmailMessage()
    message["Subject"] = "CCE 2.0 — Reset your password"
    message["From"] = sender
    message["To"] = to_email
    message.set_content(
        "Hi,\n\n"
        "We received a request to reset your CCE 2.0 password. "
        "Open the link below within 30 minutes to choose a new password:\n\n"
        f"{reset_url}\n\n"
        "If you did not ask for this, you can ignore this email — "
        "your password will not change.\n\n"
        "— CCE 2.0\n"
    )
    with smtplib.SMTP(host, port, timeout=15) as server:
        if (os.environ.get("SMTP_TLS") or _env.get("SMTP_TLS", "1")) != "0":
            server.starttls()
        if user:
            server.login(user, password)
        server.send_message(message)
    return True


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


@app.get("/health")
def health():
    """Liveness probe (Render health checks, uptime monitors)."""
    try:
        db().command("ping", timeoutMS=3000)
        database = "ok"
    except Exception:
        database = "unavailable"
    return {
        "status": "ok",
        "database": database,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/exam-details", response_class=HTMLResponse)
def exam_details_page(request: Request):
    ist = timezone(timedelta(hours=5, minutes=30))
    now = datetime.now(timezone.utc)
    return templates.TemplateResponse(
        request=request,
        name="exam-details.html",
        context={
            "active_page": "exam",
            "current_user": get_current_user(request),
            "applications_open": now <= datetime(2026, 11, 30, 23, 59, tzinfo=ist),
            "fee_open": now <= datetime(2026, 12, 2, 23, 59, tzinfo=ist),
        },
    )


@app.get("/privacy", response_class=HTMLResponse)
def privacy_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="privacy.html",
        context={
            "active_page": "",
            "current_user": get_current_user(request),
        },
    )


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    maintainer = {
        "name": "Piyush Makwana",
        "email": "in34surat@ecgc.in",
        "profile_image_url": "",
    }
    try:
        doc = users_col().find_one(
            {"email": maintainer["email"]}, {"_id": 0, "profile_image_url": 1}
        )
        if doc:
            maintainer["profile_image_url"] = doc.get("profile_image_url") or ""
    except Exception:
        pass
    current = get_current_user(request)
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={
            "active_page": "",
            "current_user": current,
            "maintainer": maintainer,
            "category": get_user_category(current["email"]) if current else "General",
            "categories": VALID_CATEGORIES,
            "category_saved": request.query_params.get("saved") == "category",
            "exam_date": get_user_exam_date(current["email"]).isoformat()
            if current
            else EXAM_DATE.isoformat(),
            "exam_date_saved": request.query_params.get("saved") == "exam-date",
        },
    )


@app.post("/settings/category")
async def settings_category_save(request: Request):
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    form = parse_qs((await request.body()).decode("utf-8"))
    category = form.get("category", [""])[0]
    if category not in VALID_CATEGORIES:
        category = "General"
    try:
        users_col().update_one(
            {"email": current["email"]},
            {"$set": {"category": category, "updated_at": datetime.now(timezone.utc)}},
        )
    except Exception:
        pass
    return RedirectResponse("/settings?saved=category", status_code=303)


@app.post("/settings/exam-date")
async def settings_exam_date_save(request: Request):
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    form = parse_qs((await request.body()).decode("utf-8"))
    try:
        exam_date = date.fromisoformat(form.get("exam_date", [""])[0])
    except ValueError:
        exam_date = EXAM_DATE
    try:
        users_col().update_one(
            {"email": current["email"]},
            {
                "$set": {
                    "exam_date": exam_date.isoformat(),
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
    except Exception:
        pass
    return RedirectResponse("/settings?saved=exam-date", status_code=303)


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
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    recent_attempts = []
    best_score = None
    attempts_count = 0
    try:
        attempts_count = attempts_col().count_documents({"email": current["email"]})
        docs = list(
            attempts_col()
            .find({"email": current["email"]}, {"_id": 0})
            .sort("submitted_at", -1)
            .limit(20)
        )
        best_doc = (
            attempts_col()
            .find({"email": current["email"]}, {"_id": 0, "score": 1})
            .sort("score", -1)
            .limit(1)
            .next()
        )
        if best_doc:
            best_score = best_doc.get("score") or 0
        for attempt in docs[:5]:
            attempt["date_display"], attempt["time_display"] = format_date_and_time(
                attempt.get("submitted_at")
            )
            attempt["duration_display"] = format_duration(attempt.get("elapsed_seconds"))
            recent_attempts.append(attempt)
    except Exception:
        recent_attempts = []
        best_score = None
        attempts_count = 0
    return templates.TemplateResponse(
        request=request,
        name="papers.html",
        context={
            "active_page": "papers",
            "current_user": current,
            "recent_attempts": recent_attempts,
            "best_score": best_score,
            "attempts_count": attempts_count,
            "sectional_blueprint": [
                {
                    "name": CA_SECTION,
                    "question_count": 30,
                    "marks": 30,
                    "duration_minutes": 24,
                    "icon": "newspaper",
                    "description": "Monthly current-affairs questions from the CA Latest bank.",
                    "available": available_ca_questions(),
                    "is_ca": True,
                },
                *[
                    {
                        **spec,
                        "available": available_section_questions(
                            spec["name"], spec["question_count"]
                        ),
                    }
                    for spec in SECTIONAL_BLUEPRINT
                ],
            ],
        },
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
            "is_mock": False,
        },
    )


@app.get("/mock", response_class=HTMLResponse)
def mock_test_page(
    request: Request, section: str = "", count: int | None = None, ca: str = ""
):
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    is_ca = (
        str(ca or "").lower() in {"1", "true", "yes"} or section == CA_SECTION
    )
    spec = get_sectional_spec(section) if section and not is_ca else None
    if section and not is_ca and spec is None:
        return RedirectResponse("/papers?mode=sectional", status_code=302)
    if is_ca:
        wanted = clamp_question_count(count, 30, available_ca_questions())
    elif spec:
        available = available_section_questions(spec["name"], spec["question_count"])
        wanted = clamp_question_count(count, spec["question_count"], available)
    else:
        wanted = 150
    paper = (
        {
            "paper": "CA Latest Mock",
            "total_questions": wanted,
            "total_marks": wanted,
            "section": CA_SECTION,
        }
        if is_ca
        else (
            {
                "paper": "Sectional Mock",
                "total_questions": wanted,
                "total_marks": wanted,
                "section": spec["name"],
            }
            if spec
            else {"paper": "Random Mock", "total_questions": 150, "total_marks": 150}
        )
    )
    return templates.TemplateResponse(
        request=request,
        name="test.html",
        context={
            "paper": paper,
            "duration_seconds": section_duration_minutes(wanted)
            if (is_ca or spec)
            else DURATION_SECONDS,
            "active_page": "papers",
            "current_user": current,
            "is_mock": True,
            "is_ca": is_ca,
            "is_sectional": bool(spec),
            "section_name": spec["name"] if spec else "",
            "question_count": wanted if (is_ca or spec) else 150,
        },
    )


LOGIN_NOTICES = {
    "password_reset": "Your password has been updated. Sign in with your new password.",
}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if get_current_user(request):
        return RedirectResponse("/papers", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={
            "active_page": "login",
            "current_user": None,
            "error": None,
            "notice": LOGIN_NOTICES.get(request.query_params.get("notice", "")),
        },
    )


@app.post("/login")
async def login_submit(request: Request):
    form = parse_qs((await request.body()).decode("utf-8"))
    email = form.get("email", [""])[0]
    password = form.get("password", [""])[0]
    user = authenticate(email, password)
    if not user:
        record_event(request, email, "login", False)
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={
                "active_page": "login",
                "current_user": None,
                "error": "Invalid email or password. Please try again.",
                "notice": None,
            },
            status_code=401,
        )
    record_event(request, user["email"], "login", True)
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


@app.get("/forgot-password", response_class=HTMLResponse)
def forgot_password_page(request: Request):
    if get_current_user(request):
        return RedirectResponse("/papers", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="forgot.html",
        context={"active_page": "login", "current_user": None, "sent": False},
    )


@app.post("/forgot-password")
async def forgot_password_submit(request: Request):
    form = parse_qs((await request.body()).decode("utf-8"))
    email = form.get("email", [""])[0].strip().lower()
    user = None
    try:
        candidate = users_col().find_one({"email": email})
        if candidate and candidate.get("status") != "disabled":
            user = candidate
    except Exception:
        user = None
    if user:
        token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        try:
            password_resets_col().delete_many({"email": email})
            password_resets_col().insert_one(
                {
                    "email": email,
                    "token_hash": _hash_token(token),
                    "expires_at": now + timedelta(minutes=30),
                    "created_at": now,
                    "used": False,
                }
            )
            reset_url = str(request.url_for("reset_password_page")) + "?token=" + quote_plus(token)
            await run_in_threadpool(send_reset_email, email, reset_url)
        except Exception:
            pass
    record_event(request, email, "password_reset_requested", bool(user))
    # Generic response either way so accounts cannot be enumerated.
    return templates.TemplateResponse(
        request=request,
        name="forgot.html",
        context={"active_page": "login", "current_user": None, "sent": True},
    )


@app.get("/reset-password", response_class=HTMLResponse)
def reset_password_page(request: Request):
    if get_current_user(request):
        return RedirectResponse("/papers", status_code=302)
    token = request.query_params.get("token", "")
    valid = _valid_reset_doc(token) is not None
    return templates.TemplateResponse(
        request=request,
        name="reset.html",
        context={
            "active_page": "login",
            "current_user": None,
            "token": token,
            "valid": valid,
            "error": None if valid else "This reset link is invalid or has expired. Request a new one below.",
        },
    )


@app.post("/reset-password")
async def reset_password_submit(request: Request):
    form = parse_qs((await request.body()).decode("utf-8"))
    token = form.get("token", [""])[0]
    new_password = form.get("new_password", [""])[0]
    confirm_password = form.get("confirm_password", [""])[0]
    doc = _valid_reset_doc(token)

    def render(error: str, valid: bool, status_code: int = 400):
        return templates.TemplateResponse(
            request=request,
            name="reset.html",
            context={
                "active_page": "login",
                "current_user": None,
                "token": token,
                "valid": valid,
                "error": error,
            },
            status_code=status_code,
        )

    if not doc:
        return render("This reset link is invalid or has expired. Request a new one from the sign-in page.", False)
    if len(new_password) < 6:
        return render("Your new password must be at least 6 characters.", True)
    if new_password != confirm_password:
        return render("The two passwords do not match.", True)
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", new_password.encode("utf-8"), salt, 600_000).hex()
    try:
        users_col().update_one(
            {"email": doc["email"]},
            {"$set": {"salt": salt.hex(), "password_hash": digest, "iterations": 600_000,
                      "updated_at": datetime.now(timezone.utc).isoformat()}},
        )
        password_resets_col().update_one(
            {"_id": doc["_id"]}, {"$set": {"used": True, "used_at": datetime.now(timezone.utc)}}
        )
    except Exception:
        return render("Something went wrong. Please try again in a moment.", True)
    record_event(request, doc["email"], "password_reset", True)
    return RedirectResponse("/login?notice=password_reset", status_code=303)


MAX_PROFILE_IMAGE_BYTES = 2 * 1024 * 1024  # 2 MB
PROFILE_IMAGE_TYPES = {"image/png": "png", "image/jpeg": "jpeg", "image/webp": "webp"}


def upload_profile_image(email: str, image_bytes: bytes, content_type: str) -> str:
    """Upload a profile picture to Cloudinary (same env vars as
    scripts/upload_images.py) and return its secure_url.

    Credentials come from CLOUDINARY_* environment variables, or from
    atlas-credentials.env locally. Raises RuntimeError if not configured
    or the upload fails.
    """
    cloud_name = (
        os.environ.get("CLOUDINARY_CLOUD_NAME")
        or _env.get("CLOUDINARY_CLOUD_NAME", "")
        or "evfjeslt"  # public cloud name (appears in image URLs); key/secret stay secret
    )
    api_key = os.environ.get("CLOUDINARY_API_KEY") or _env.get("CLOUDINARY_API_KEY", "")
    api_secret = os.environ.get("CLOUDINARY_API_SECRET") or _env.get("CLOUDINARY_API_SECRET", "")
    if not (cloud_name and api_key and api_secret):
        raise RuntimeError("Cloudinary is not configured")

    import cloudinary
    import cloudinary.uploader

    cloudinary.config(cloud_name=cloud_name, api_key=api_key, api_secret=api_secret, secure=True)
    public_id = "cce2/profile/" + re.sub(r"[^A-Za-z0-9_-]", "_", email)
    data_uri = f"data:{content_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"
    result = cloudinary.uploader.upload(
        data_uri,
        public_id=public_id,
        overwrite=True,
        resource_type="image",
    )
    url = result.get("secure_url") if isinstance(result, dict) else None
    if not url:
        raise RuntimeError("Cloudinary upload returned no URL")
    return url


def _signup_template(request: Request, error: str | None, values: dict[str, str], status_code: int = 400):
    return templates.TemplateResponse(
        request=request,
        name="signup.html",
        context={
            "active_page": "signup",
            "current_user": None,
            "error": error,
            "form_name": values.get("name", ""),
            "form_email": values.get("email", ""),
        },
        status_code=status_code,
    )


@app.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request):
    if get_current_user(request):
        return RedirectResponse("/papers", status_code=302)
    return _signup_template(request, None, {}, status_code=200)


@app.post("/signup")
async def signup_submit(
    request: Request,
    name: str = Form(...),
    email: str = Form(""),
    email_local: str = Form(""),
    email_domain: str = Form(""),
    password: str = Form(...),
    confirm_password: str = Form(...),
    profile_image: UploadFile | None = File(None),
):
    raw_email = email.strip().lower()
    if not raw_email and email_local.strip():
        local_part = email_local.strip().lower().lstrip("@")
        domain_part = email_domain.strip().lower().lstrip("@")
        raw_email = f"{local_part}@{domain_part}" if local_part else ""
    values = {"name": name, "email": raw_email}
    name = name.strip()[:60]

    if not name:
        return _signup_template(request, "Name is mandatory. Please enter your full name.", values)
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", raw_email or ""):
        return _signup_template(
            request,
            "Enter a valid email address (for example, yourname@gmail.com).",
            values,
        )
    if len(password) < 6:
        return _signup_template(request, "Password must be at least 6 characters.", values)
    if password != confirm_password:
        return _signup_template(request, "Password and confirmation do not match.", values)

    email = raw_email

    image_bytes: bytes | None = None
    image_type = ""
    if profile_image is not None and profile_image.filename:
        content_type = (profile_image.content_type or "").lower()
        if content_type not in PROFILE_IMAGE_TYPES:
            return _signup_template(
                request, "Profile picture must be a PNG, JPG or WebP image.", values
            )
        image_bytes = await profile_image.read()
        if len(image_bytes) > MAX_PROFILE_IMAGE_BYTES:
            return _signup_template(
                request, "Profile picture is too large — please upload an image up to 2 MB.", values
            )
        if not image_bytes:
            image_bytes = None
        else:
            image_type = content_type

    try:
        if users_col().find_one({"email": email}, {"_id": 1}):
            return _signup_template(
                request,
                "An account with this email already exists. Please sign in instead.",
                values,
                status_code=409,
            )
    except Exception:
        return _signup_template(
            request, "The sign-up service is unavailable right now. Please try again.", values, status_code=503
        )

    image_url = ""
    if image_bytes:
        try:
            image_url = await run_in_threadpool(
                upload_profile_image, email, image_bytes, image_type
            )
        except Exception as exc:
            if "not configured" in str(exc):
                message = (
                    "Profile picture upload is not configured on the server yet "
                    "(Cloudinary credentials missing). You can create the account "
                    "without a picture for now."
                )
            else:
                message = "Your profile picture could not be uploaded. Please try again, or create the account without a picture."
            return _signup_template(
                request,
                message,
                values,
                status_code=503,
            )

    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000).hex()
    now = datetime.now(timezone.utc).isoformat()
    doc: dict[str, Any] = {
        "email": email,
        "name": name,
        "salt": salt.hex(),
        "password_hash": digest,
        "iterations": 600_000,
        "created_at": now,
        "updated_at": now,
        "has_profile_image": bool(image_url),
        "profile_image_url": image_url,
    }
    try:
        users_col().insert_one(doc)
    except DuplicateKeyError:
        return _signup_template(
            request,
            "An account with this email already exists. Please sign in instead.",
            values,
            status_code=409,
        )

    record_event(request, email, "signup", True)
    response = RedirectResponse("/papers", status_code=303)
    response.set_cookie(
        SESSION_COOKIE,
        make_session_token(email),
        max_age=SESSION_MAX_AGE,
        path="/",
        httponly=True,
        samesite="lax",
    )
    return response


@app.get("/profile/image")
def profile_image(request: Request):
    """Redirect to the user's Cloudinary profile-picture URL."""
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    url = current.get("profile_image_url") or ""
    if not url:
        return PlainTextResponse("No profile picture", status_code=404)
    return RedirectResponse(url, status_code=302)


@app.post("/logout")
def logout():
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.get("/profile", response_class=HTMLResponse)
def profile_page(request: Request):
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    try:
        user = users_col().find_one(
            {"email": current["email"]},
            {"_id": 0, "salt": 0, "password_hash": 0, "iterations": 0, "profile_image": 0},
        )
    except Exception:
        user = None
    notices = {
        "profile_updated": "Profile updated successfully.",
        "image_updated": "Profile picture updated successfully.",
    }
    errors = {
        "name_empty": "Name cannot be empty.",
        "short_password": "New password must be at least 6 characters.",
        "mismatch": "New password and confirmation do not match.",
        "bad_image": "Profile picture must be a PNG, JPG or WebP image.",
        "image_too_large": "Profile picture is too large — please upload an image up to 2 MB.",
        "image_upload_failed": "Profile picture could not be uploaded. Please try again.",
        "image_not_configured": "Profile picture upload is not configured on the server yet (Cloudinary credentials missing).",
    }
    stats = {"mocks_taken": 0, "best_score_display": "", "best_rank": None}
    try:
        ranked = list(
            attempts_col()
            .find({}, {"_id": 0, "email": 1, "score": 1, "total": 1})
            .sort([("score", -1), ("accuracy", -1), ("submitted_at", 1)])
            .limit(500)
        )
        mine = [a for a in ranked if a.get("email") == current["email"]]
        stats["mocks_taken"] = len(mine)
        if mine:
            best = mine[0]
            stats["best_score_display"] = f"{best.get('score')} / {best.get('total')}"
            for position, attempt in enumerate(ranked, start=1):
                if attempt.get("email") == current["email"]:
                    stats["best_rank"] = position
                    break
    except Exception:
        pass
    return templates.TemplateResponse(
        request=request,
        name="profile.html",
        context={
            "active_page": "",
            "current_user": current,
            "profile": user or current,
            "member_since": format_date_and_time((user or {}).get("created_at"))[0],
            "stats": stats,
            "notice": notices.get(request.query_params.get("notice", "")),
            "error": errors.get(request.query_params.get("error", "")),
        },
    )


@app.post("/profile/update")
async def profile_update_submit(request: Request):
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    form = parse_qs((await request.body()).decode("utf-8"))
    name = form.get("name", [""])[0].strip()[:60]
    new_password = form.get("new_password", [""])[0]
    confirm_password = form.get("confirm_password", [""])[0]
    if not name:
        return RedirectResponse("/profile?error=name_empty", status_code=303)
    if new_password or confirm_password:
        if len(new_password) < 6:
            return RedirectResponse("/profile?error=short_password", status_code=303)
        if new_password != confirm_password:
            return RedirectResponse("/profile?error=mismatch", status_code=303)
    updates: dict[str, Any] = {
        "name": name,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if new_password:
        salt = secrets.token_bytes(16)
        updates["salt"] = salt.hex()
        updates["password_hash"] = hashlib.pbkdf2_hmac(
            "sha256", new_password.encode("utf-8"), salt, 600_000
        ).hex()
        updates["iterations"] = 600_000
    users_col().update_one({"email": current["email"]}, {"$set": updates})
    if new_password:
        record_event(request, current["email"], "password_changed", True)
    return RedirectResponse("/profile?notice=profile_updated", status_code=303)


@app.post("/profile/image")
async def profile_image_submit(request: Request, profile_image: UploadFile | None = File(None)):
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    if profile_image is None or not profile_image.filename:
        return RedirectResponse("/profile?error=bad_image", status_code=303)
    content_type = (profile_image.content_type or "").lower()
    if content_type not in PROFILE_IMAGE_TYPES:
        return RedirectResponse("/profile?error=bad_image", status_code=303)
    image_bytes = await profile_image.read()
    if not image_bytes:
        return RedirectResponse("/profile?error=bad_image", status_code=303)
    if len(image_bytes) > MAX_PROFILE_IMAGE_BYTES:
        return RedirectResponse("/profile?error=image_too_large", status_code=303)
    try:
        url = await run_in_threadpool(
            upload_profile_image, current["email"], image_bytes, content_type
        )
    except Exception as exc:
        error = "image_not_configured" if "not configured" in str(exc) else "image_upload_failed"
        return RedirectResponse(f"/profile?error={error}", status_code=303)
    users_col().update_one(
        {"email": current["email"]},
        {
            "$set": {
                "profile_image_url": url,
                "has_profile_image": True,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
        },
    )
    return RedirectResponse("/profile?notice=image_updated", status_code=303)


@app.get("/ranking", response_class=HTMLResponse)
def ranking_page(request: Request):
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    try:
        recent = list(
            attempts_col()
            .find({}, {"_id": 0})
            .sort([("submitted_at", -1)])
            .limit(2000)
        )
    except Exception:
        recent = []
    # Public ranking shows every student once, using only their most recent
    # full mock attempt. Sectional practice never enters this leaderboard.
    latest_by_email: dict[str, dict[str, Any]] = {}
    for attempt in recent:
        if is_sectional_attempt(attempt):
            continue
        email = attempt.get("email") or ""
        if email and email not in latest_by_email:
            latest_by_email[email] = attempt
    attempts = sorted(
        latest_by_email.values(),
        key=lambda a: (
            -float(a.get("score") or 0),
            -float(a.get("accuracy") or 0),
            str(a.get("submitted_at") or ""),
        ),
    )[:500]
    # Join profile pictures from users so the ranking shows each student's photo.
    image_by_email: dict[str, str] = {}
    if attempts:
        try:
            emails = sorted({a.get("email") for a in attempts if a.get("email")})
            for user in users_col().find(
                {"email": {"$in": emails}}, {"_id": 0, "email": 1, "profile_image_url": 1}
            ):
                image_by_email[user["email"]] = user.get("profile_image_url") or ""
        except Exception:
            image_by_email = {}
    for index, attempt in enumerate(attempts, start=1):
        attempt["rank"] = index
        attempt["profile_image_url"] = image_by_email.get(attempt.get("email") or "", "")
        attempt["date_display"], attempt["time_display"] = format_date_and_time(
            attempt.get("submitted_at")
        )
        # Single "Submitted" display, e.g. "13 Dec, 10:56 AM" (no year/IST).
        short_date = attempt["date_display"].rsplit(" ", 1)[0]
        if len(short_date) > 1 and short_date[0] == "0" and short_date[1].isdigit():
            short_date = short_date[1:]
        attempt["submitted_display"] = (
            f"{short_date}, {attempt['time_display'].removesuffix(' IST')}"
        )
        attempt["duration_display"] = format_duration(attempt.get("elapsed_seconds"))
        attempt["is_mine"] = attempt.get("email") == current["email"]
    # Each student appears once, so this is the signed-in user's latest rank.
    your_best = next(
        (a for a in attempts if a.get("email") == current["email"]), None
    )
    return templates.TemplateResponse(
        request=request,
        name="ranking.html",
        context={
            "active_page": "ranking",
            "current_user": current,
            "attempts": attempts,
            "your_best": your_best,
        },
    )


@app.get("/results", response_class=HTMLResponse)
def results_page(request: Request):
    """Personal hub: every saved Full Mock and Sectional Mock attempt."""
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    filter_by = request.query_params.get("filter", "all")
    if filter_by not in ("all", "full", "sectional"):
        filter_by = "all"
    try:
        docs = list(
            attempts_col()
            .find({"email": current["email"]})
            .sort("submitted_at", -1)
            .limit(200)
        )
    except Exception:
        docs = []
    counts = {
        "all": len(docs),
        "full": sum(1 for a in docs if not is_sectional_attempt(a)),
        "sectional": sum(1 for a in docs if is_sectional_attempt(a)),
    }
    if filter_by == "full":
        docs = [a for a in docs if not is_sectional_attempt(a)]
    elif filter_by == "sectional":
        docs = [a for a in docs if is_sectional_attempt(a)]
    for attempt in docs:
        prepare_attempt_display(attempt)
        attempt["has_details"] = bool(attempt.get("details"))
    return templates.TemplateResponse(
        request=request,
        name="results.html",
        context={
            "active_page": "results",
            "current_user": current,
            "attempts": docs,
            "filter": filter_by,
            "counts": counts,
        },
    )


def clean_question_text(text: Any) -> str:
    """Strip trailing numeric artifacts (e.g. '?255') left in bank prompts."""
    cleaned = str(text or "")
    cleaned = re.sub(r"([?.!])\s*\d{2,}\s*$", r"\1", cleaned)
    cleaned = re.sub(r"\s\d{6,}\s*$", "", cleaned)
    return cleaned.strip()


def _subject_short_label(name: str) -> str:
    if name == "General Awareness and Current Affairs":
        return "General Awareness"
    return name


def _weakest_section_row(rows: list[dict[str, Any]], order: list[str]) -> str:
    """Section with the lowest accuracy among attempted sections, blueprint order breaks ties."""
    best_name = ""
    best_key: tuple[float, int] | None = None
    for index, name in enumerate(order):
        row = next((r for r in rows if r.get("name") == name), None)
        if not row:
            continue
        attempted = int(row.get("correct") or 0) + int(row.get("wrong") or 0)
        if not attempted:
            continue
        accuracy = int(row.get("correct") or 0) * 100 / attempted
        key = (accuracy, index)
        if best_key is None or key < best_key:
            best_key = key
            best_name = name
    return best_name


@app.get("/results/{attempt_id}", response_class=HTMLResponse)
def result_detail_page(request: Request, attempt_id: str):
    """Full score breakdown plus question-by-answer review for one attempt."""
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    try:
        oid = ObjectId(attempt_id)
    except Exception:
        raise HTTPException(status_code=404, detail="Result not found.")
    attempt = attempts_col().find_one({"_id": oid, "email": current["email"]})
    if not attempt:
        raise HTTPException(status_code=404, detail="Result not found.")
    prepare_attempt_display(attempt)

    # Normalize every question into one review array. The summary KPIs, the
    # section breakdown and the filter counts are all derived from this same
    # array below, so the numbers on the page always reconcile.
    details = list(attempt.get("details") or [])
    for position, item in enumerate(details, start=1):
        chosen = item.get("chosen")
        correct = item.get("answer_index")
        if not item.get("scored") or not isinstance(correct, int):
            item["status"] = "skipped"
        elif chosen is None:
            item["status"] = "skipped"
        elif chosen == correct:
            item["status"] = "correct"
        else:
            item["status"] = "wrong"
        # Stored "number" is the question bank's own numbering (duplicated,
        # out of order); the review numbers questions by attempt position.
        item["display_number"] = position
        item["prompt"] = clean_question_text(
            item.get("question") or item.get("question_gu") or ""
        )
        item["answer_options"] = item.get("options") or item.get("options_gu") or []
        item["answer_images"] = item.get("option_images") or item.get("option_images_gu") or []
        item["has_option_images"] = any(
            (isinstance(entry, list) and entry) or isinstance(entry, str) and entry
            for entry in item["answer_images"]
        )

    subject_order = [spec["name"] for spec in SECTIONAL_BLUEPRINT]
    subject_filters: list[dict[str, Any]] = []
    section_rows: list[dict[str, Any]] = []
    retake_url = "/mock"
    practice_url = "/papers?mode=sectional"
    if details:
        counts = {"correct": 0, "wrong": 0, "skipped": 0}
        by_section: dict[str, dict[str, Any]] = {}
        for item in details:
            counts[item["status"]] += 1
            name = item.get("section") or "Other"
            row = by_section.get(name)
            if row is None:
                row = {
                    "name": name,
                    "score": 0,
                    "correct": 0,
                    "wrong": 0,
                    "unattempted": 0,
                    "total": 0,
                }
                by_section[name] = row
            row["total"] += 1
            if item["status"] == "correct":
                row["correct"] += 1
                row["score"] += 1
            elif item["status"] == "wrong":
                row["wrong"] += 1
                row["score"] -= 0.25
            else:
                row["unattempted"] += 1

        attempted = counts["correct"] + counts["wrong"]
        attempt["correct"] = counts["correct"]
        attempt["wrong"] = counts["wrong"]
        attempt["unattempted"] = counts["skipped"]
        attempt["total"] = len(details)
        attempt["score"] = round(counts["correct"] - counts["wrong"] * 0.25, 2)
        attempt["accuracy"] = (
            round(counts["correct"] * 100 / attempted, 1) if attempted else 0.0
        )

        ordered_names = [n for n in subject_order if n in by_section]
        ordered_names += [n for n in by_section if n not in subject_order]
        for name in ordered_names:
            row = by_section[name]
            row["score"] = round(row["score"], 2)
            section_rows.append(row)
            subject_filters.append(
                {
                    "name": name,
                    "label": _subject_short_label(name),
                    "count": row["total"],
                }
            )

        if attempt["is_sectional"]:
            paper_label = str(attempt.get("paper") or "")
            if paper_label == "Sectional: CA Latest":
                retake_url = "/mock?ca=1&count=" + str(int(attempt.get("total") or 30))
                practice_url = retake_url
            else:
                section_name = paper_label.split(":", 1)[-1].strip()
                if section_name:
                    retake_url = "/papers?mode=sectional&section=" + quote_plus(section_name)
                    practice_url = retake_url
        if counts["wrong"]:
            weakest = _weakest_section_row(section_rows, subject_order)
            if weakest:
                practice_url = "/papers?mode=sectional&section=" + quote_plus(weakest)
    else:
        for section in attempt.get("sections") or []:
            section_rows.append(
                {
                    "name": section.get("name") or "Other",
                    "score": section.get("score", 0),
                    "correct": section.get("correct", 0),
                    "wrong": section.get("wrong", 0),
                    "unattempted": section.get("unattempted", 0),
                    "total": section.get("total", 0),
                }
            )
        if attempt["is_sectional"]:
            paper_label = str(attempt.get("paper") or "")
            if paper_label == "Sectional: CA Latest":
                retake_url = "/mock?ca=1&count=" + str(int(attempt.get("total") or 30))
                practice_url = retake_url
            else:
                section_name = paper_label.split(":", 1)[-1].strip()
                if section_name:
                    retake_url = "/papers?mode=sectional&section=" + quote_plus(section_name)
                    practice_url = retake_url

    return templates.TemplateResponse(
        request=request,
        name="result_detail.html",
        context={
            "active_page": "results",
            "current_user": current,
            "attempt": attempt,
            "details": details,
            "section_rows": section_rows,
            "subject_filters": subject_filters,
            "retake_url": retake_url,
            "practice_url": practice_url,
        },
    )


@app.get("/analysis", response_class=HTMLResponse)
def analysis_page(request: Request):
    """Personal analytics: KPIs, accuracy/score timeline and subject breakdown."""
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    try:
        docs = list(
            attempts_col()
            .find({"email": current["email"]})
            .sort("submitted_at", 1)
            .limit(200)
        )
    except Exception:
        docs = []
    for attempt in docs:
        prepare_attempt_display(attempt)

    def as_float(value: Any) -> float:
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            return 0.0

    total = len(docs)
    accuracies = [as_float(a.get("accuracy")) for a in docs]
    avg_accuracy = round(sum(accuracies) / total, 1) if total else 0.0
    best_score = max((as_float(a.get("score")) for a in docs), default=0.0)
    accuracy_shift = round(accuracies[-1] - accuracies[-2], 1) if total > 1 else 0.0

    timeline = [
        {
            "id": a["question_id"],
            "label": a["submitted_display"],
            "title": a["title"],
            "accuracy": as_float(a.get("accuracy")),
            "score": as_float(a.get("score")),
            "total": int(a.get("total") or 0),
            "type": "sectional" if a["is_sectional"] else "full",
        }
        for a in docs
    ]

    subject_names = [spec["name"] for spec in SECTIONAL_BLUEPRINT]
    subjects = []
    for name in subject_names:
        correct = attempted = question_total = 0
        pace_total = 0.0
        for attempt in docs:
            questions_in_attempt = max(1, int(attempt.get("total") or 1))
            per_question = as_float(attempt.get("elapsed_seconds")) / questions_in_attempt
            details = attempt.get("details") or []
            if details:
                relevant = [
                    d for d in details
                    if (d.get("section") or "Other") == name and d.get("scored")
                ]
                if not relevant:
                    continue
                question_total += len(relevant)
                pace_total += per_question * len(relevant)
                for item in relevant:
                    chosen = item.get("chosen")
                    if chosen is None:
                        continue
                    attempted += 1
                    if chosen == item.get("answer_index"):
                        correct += 1
            else:
                entry = next(
                    (s for s in (attempt.get("sections") or []) if s.get("name") == name),
                    None,
                )
                if not entry:
                    continue
                question_total += int(entry.get("total") or 0)
                pace_total += per_question * int(entry.get("total") or 0)
                attempted += int(entry.get("correct") or 0) + int(entry.get("wrong") or 0)
                correct += int(entry.get("correct") or 0)
        accuracy = round(correct * 100 / attempted, 1) if attempted else 0.0
        pace = round(pace_total / question_total, 1) if question_total else 0.0
        subjects.append(
            {
                "name": name,
                "accuracy": accuracy,
                "pace": pace,
                "attempted": attempted,
                "practise_url": "/papers?mode=sectional&section=" + quote_plus(name),
            }
        )
    weakest = min(
        (s for s in subjects if s["accuracy"] > 0),
        key=lambda s: s["accuracy"],
        default=None,
    )

    return templates.TemplateResponse(
        request=request,
        name="analysis.html",
        context={
            "active_page": "analysis",
            "current_user": current,
            "total_mocks": total,
            "avg_accuracy": avg_accuracy,
            "best_score": best_score,
            "accuracy_shift": accuracy_shift,
            "timeline": timeline,
            "subjects": subjects,
            "weakest": weakest,
        },
    )


# ---------------------------------------------------------------------------
# Personal preparation plan built from the candidate's own sectional attempts
# ---------------------------------------------------------------------------

EXAM_DATE = date(2026, 12, 21)

# CCE 1.0 official category cut-offs (out of 150) drive each category's target.
PREP_TARGETS = {
    "General": 118,
    "EWS": 112,
    "SEBC": 112,
    "SC": 112,
    "ST": 100,
}

CATEGORY_SECTION_TARGETS = {
    "General": {
        "Reasoning": 48,
        "Quantitative Aptitude": 28,
        "General Awareness and Current Affairs": 17,
        "English": 11,
        "Gujarati": 14,
    },
    "EWS": {
        "Reasoning": 46,
        "Quantitative Aptitude": 27,
        "General Awareness and Current Affairs": 15,
        "English": 10,
        "Gujarati": 14,
    },
    "SEBC": {
        "Reasoning": 46,
        "Quantitative Aptitude": 27,
        "General Awareness and Current Affairs": 15,
        "English": 10,
        "Gujarati": 14,
    },
    "SC": {
        "Reasoning": 46,
        "Quantitative Aptitude": 27,
        "General Awareness and Current Affairs": 15,
        "English": 10,
        "Gujarati": 14,
    },
    "ST": {
        "Reasoning": 41,
        "Quantitative Aptitude": 24,
        "General Awareness and Current Affairs": 13,
        "English": 10,
        "Gujarati": 12,
    },
}

VALID_CATEGORIES = tuple(PREP_TARGETS)

PREP_BLUEPRINT = [
    {
        "name": "Reasoning",
        "short": "Reasoning",
        "icon": "psychology",
        "exam_marks": 60,
        "target": 46,
        "focus": "Attempt all 60 questions. Pick easy puzzles first, then return to the long chains — speed matters more than perfection here.",
    },
    {
        "name": "Quantitative Aptitude",
        "short": "Quantitative Aptitude",
        "icon": "calculate",
        "exam_marks": 30,
        "target": 27,
        "focus": "Use your maths background for speed: percentages, ratios, averages and data interpretation first. Attempt all 30.",
    },
    {
        "name": "General Awareness and Current Affairs",
        "short": "General Awareness",
        "icon": "public",
        "exam_marks": 30,
        "target": 15,
        "focus": "One CA mock daily plus Gujarat static GK, awards, schemes and recent appointments. This is the fastest score to lift.",
    },
    {
        "name": "English",
        "short": "English",
        "icon": "language",
        "exam_marks": 15,
        "target": 10,
        "focus": "Eliminate two options before choosing. Revise articles, tenses, voice, narration and common idioms.",
    },
    {
        "name": "Gujarati",
        "short": "Gujarati",
        "icon": "language",
        "exam_marks": 15,
        "target": 14,
        "focus": "Your accuracy is already strong — just finish all 15 questions. Revise grammar and commonly confused words.",
    },
]

PREP_CUTOFFS = [
    {"category": "General", "group_a": 118.38, "group_b": 113.88},
    {"category": "EWS", "group_a": 110.99, "group_b": 103.69},
    {"category": "SEBC", "group_a": 111.43, "group_b": 106.57},
    {"category": "SC", "group_a": 110.96, "group_b": 106.04},
    {"category": "ST", "group_a": 95.08, "group_b": 88.78},
]

PREP_DAYS = [
    {
        "title": "Speed audit",
        "tasks": [
            "Take one full 150-question mock in 120 minutes.",
            "Count blank questions section-wise — the target is zero.",
            "Run the CA Latest 30-question mock.",
        ],
    },
    {
        "title": "Fix the big two",
        "tasks": [
            "Reasoning: 60 questions in 48 minutes, then review every wrong answer.",
            "Quant: 30 questions in 24 minutes with a formula sheet beside you.",
            "CA Latest: 30 questions.",
        ],
    },
    {
        "title": "Lift weak accuracy",
        "tasks": [
            "English: 15 questions in 12 minutes; revise the error patterns.",
            "General Awareness + CA: 30 questions in 24 minutes.",
            "Gujarati: 15 questions in 12 minutes; protect your accuracy.",
        ],
    },
    {
        "title": "Second full mock",
        "tasks": [
            "One full mock, strict 120-minute timer, no break.",
            "Compare with Day 1: attempts first, accuracy second.",
            "CA Latest: 60 questions in 48 minutes.",
        ],
    },
    {
        "title": "Exam simulation",
        "tasks": [
            "One full mock at the same time as your real exam slot.",
            "Practice the 'no blanks' rule — guess if you must.",
            "Revise only your personal error list, no new topics.",
        ],
    },
    {
        "title": "Light revision",
        "tasks": [
            "Formula sheet, CA one-liners and Gujarati grammar only.",
            "One short 30-question CA mock to stay warm.",
            "Check admit card, centre and reporting time. Sleep 7–8 hours.",
        ],
    },
]


def get_user_category(email: str) -> str:
    try:
        doc = users_col().find_one({"email": email}, {"_id": 0, "category": 1})
    except Exception:
        doc = None
    value = str((doc or {}).get("category") or "General")
    return value if value in VALID_CATEGORIES else "General"


def get_user_exam_date(email: str) -> date:
    try:
        doc = users_col().find_one({"email": email}, {"_id": 0, "exam_date": 1})
    except Exception:
        doc = None
    value = str((doc or {}).get("exam_date") or "")
    try:
        return date.fromisoformat(value)
    except ValueError:
        return EXAM_DATE


def build_prep_plan(email: str) -> dict[str, Any]:
    """Turn the candidate's latest sectional mocks into a 150-mark action plan."""
    category = get_user_category(email)
    targets = CATEGORY_SECTION_TARGETS[category]
    try:
        attempts = list(
            attempts_col()
            .find({"email": email, "paper": {"$regex": "^Sectional:"}}, {"_id": 0})
            .sort("submitted_at", -1)
            .limit(120)
        )
    except Exception:
        attempts = []

    latest: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for attempt in attempts:
        sections = attempt.get("sections") or []
        if not sections:
            continue
        entry = sections[0]
        name = str(entry.get("name") or "").strip()
        if name and name not in latest:
            latest[name] = (attempt, entry)

    rows: list[dict[str, Any]] = []
    for spec in PREP_BLUEPRINT:
        pair = latest.get(spec["name"])
        if pair:
            attempt, entry = pair
            mock_total = int(entry.get("total") or 0)
            correct = int(entry.get("correct") or 0)
            wrong = int(entry.get("wrong") or 0)
            blank = int(entry.get("unattempted") or 0)
            score = float(entry.get("score") or 0)
            attempted = correct + wrong
            accuracy = round(correct * 100 / attempted, 1) if attempted else 0.0
            current = round(score / mock_total * spec["exam_marks"], 1) if mock_total else 0.0
            projected_raw = max(0.0, mock_total * (1.25 * accuracy / 100 - 0.25)) if attempted else 0.0
            projected_marks = projected_raw / mock_total * spec["exam_marks"] if mock_total else 0.0
            projected = round(projected_marks, 1)
            elapsed = int(attempt.get("elapsed_seconds") or 0)
            pace = round(elapsed / attempted, 1) if attempted else 0.0
        else:
            mock_total = correct = wrong = blank = attempted = elapsed = 0
            score = accuracy = current = projected = projected_marks = pace = 0.0

        if spec["name"] == CA_SECTION:
            practice_url = "/mock?ca=1&count=30"
        else:
            practice_url = "/papers?mode=sectional&section=" + quote_plus(spec["name"])

        rows.append(
            {
                **spec,
                "mock_total": mock_total,
                "correct": correct,
                "wrong": wrong,
                "blank": blank,
                "attempted": attempted,
                "score": round(score, 2),
                "accuracy": accuracy,
                "current": current,
                "projected": projected,
                "projected_marks": projected_marks,
                "target": targets[spec["name"]],
                "gap": round(max(0.0, targets[spec["name"]] - current), 1),
                "pace": pace,
                "practice_url": practice_url,
            }
        )

    exam_date = get_user_exam_date(email)
    days_left = (exam_date - datetime.now(IST).date()).days
    if days_left <= 0:
        day_indexes = [len(PREP_DAYS) - 1]
    elif days_left >= len(PREP_DAYS):
        day_indexes = list(range(len(PREP_DAYS)))
    else:
        day_indexes = list(range(days_left - 1)) + [len(PREP_DAYS) - 1]
    plan_days = [PREP_DAYS[index] for index in day_indexes]
    ranked = sorted((row for row in rows if row["mock_total"]), key=lambda row: row["accuracy"], reverse=True)
    strengths = [row["short"] for row in ranked[:3]]
    watchlist = [row["short"] for row in reversed(ranked[-2:])]

    return {
        "has_data": bool(ranked),
        "rows": rows,
        "current_total": round(sum(row["current"] for row in rows), 1),
        "projected_total": round(sum(row["projected_marks"] for row in rows), 1),
        "blank_total": sum(row["blank"] for row in rows),
        "target_total": PREP_TARGETS[category],
        "category": category,
        "category_cutoff": next(
            row for row in PREP_CUTOFFS if row["category"] == category
        ),
        "days_left": days_left,
        "days": [
            {"number": index, **day} for index, day in enumerate(plan_days, start=1)
        ],
        "strengths": strengths,
        "watchlist": watchlist,
        "cutoffs": PREP_CUTOFFS,
        "exam_date": exam_date.strftime("%d %b %Y"),
    }


@app.get("/prep-plan", response_class=HTMLResponse)
def prep_plan_page(request: Request):
    """Personal, auth-gated revision plan based on the candidate's own mocks."""
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="prep_plan.html",
        context={
            "active_page": "prep",
            "current_user": current,
            "plan": build_prep_plan(current["email"]),
        },
    )


def available_ca_questions() -> int:
    try:
        return int(
            questions_col().count_documents({"section": CA_SECTION, "status": "active"})
        )
    except Exception:
        return 0


@app.get("/ca-latest", response_class=HTMLResponse)
def ca_latest_page(request: Request):
    """All PDF-wise important notes, newest month first, plus the CA mock."""
    current = get_current_user(request)
    if not current:
        return RedirectResponse("/login", status_code=302)
    docs = load_ca_documents(ROOT_DIR / "data")
    return templates.TemplateResponse(
        request=request,
        name="ca_latest.html",
        context={
            "active_page": "ca",
            "current_user": current,
            "docs": docs,
            "total_notes": sum(doc["note_count"] for doc in docs),
            "ca_question_count": available_ca_questions(),
        },
    )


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
def submit_paper(number: int, payload: SubmitPayload, request: Request):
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
                totals["score"] -= 0.25
                section["wrong"] += 1
                section["score"] -= 0.25

        review[qid] = {"scored": True, "correct": correct, "chosen": chosen}

    totals["score"] = round(totals["score"], 2)
    accuracy = round(totals["correct"] * 100 / totals["attempted"], 1) if totals["attempted"] else 0.0
    totals["accuracy"] = accuracy

    # Save the attempt with full Q&A for later review (never block the result).
    _save_attempt(
        request,
        number,
        totals,
        payload.elapsed_seconds,
        details=build_attempt_details(questions, review, payload.marked),
        sections=sections,
    )

    return {
        "paper": number,
        "elapsedSeconds": payload.elapsed_seconds,
        "result": {**totals, "sections": sections},
        "review": review,
    }


# ---------------------------------------------------------------------------
# Random mock test: 150 questions drawn section-wise in Tier-1 weightage
# ---------------------------------------------------------------------------

MOCK_BLUEPRINT = [
    {"name": "English", "marks": 15, "question_count": 15},
    {"name": "Gujarati", "marks": 15, "question_count": 15},
    {"name": "General Awareness and Current Affairs", "marks": 30, "question_count": 30},
    {"name": "Quantitative Aptitude", "marks": 30, "question_count": 30},
    {"name": "Reasoning", "marks": 60, "question_count": 60},
]

# Official Tier-1 pace: 150 marks in 120 minutes = 0.8 minute per mark.
# Every sectional mock derives its timer from the candidate's chosen question
# count with this same rate (15 Q -> 12 min, 30 Q -> 24 min, 60 Q -> 48 min).
FULL_MOCK_QUESTIONS = 150
FULL_MOCK_MINUTES = 120


def section_duration_minutes(question_count: int) -> int:
    return max(5, round(int(question_count) * FULL_MOCK_MINUTES / FULL_MOCK_QUESTIONS))


SECTIONAL_BLUEPRINT = [
    {
        "name": "English",
        "marks": 15,
        "question_count": 15,
        "duration_minutes": 12,
        "icon": "translate",
        "description": "Language skills, grammar and comprehension.",
    },
    {
        "name": "Gujarati",
        "marks": 15,
        "question_count": 15,
        "duration_minutes": 12,
        "icon": "language",
        "description": "ગુજરાતી ભાષા કૌશલ્ય, વ્યાકરણ અને સમજણ.",
    },
    {
        "name": "General Awareness and Current Affairs",
        "marks": 30,
        "question_count": 30,
        "duration_minutes": 24,
        "icon": "public",
        "description": "Static GK, current events and Gujarat-specific facts.",
    },
    {
        "name": "Quantitative Aptitude",
        "marks": 30,
        "question_count": 30,
        "duration_minutes": 24,
        "icon": "calculate",
        "description": "Numbers, arithmetic and maths shortcuts.",
    },
    {
        "name": "Reasoning",
        "marks": 60,
        "question_count": 60,
        "duration_minutes": 48,
        "icon": "psychology",
        "description": "Logic, puzzles and analytical thinking.",
    },
]


def get_sectional_spec(section: str):
    return next((s for s in SECTIONAL_BLUEPRINT if s["name"] == section), None)


def available_section_questions(section: str, fallback: int) -> int:
    try:
        return max(
            1,
            int(
                questions_col().count_documents(
                    {"section": section, "status": "active"}
                )
            ),
        )
    except Exception:
        return max(1, int(fallback))


def clamp_question_count(count, default: int, available: int) -> int:
    try:
        value = int(count) if count is not None else default
    except (TypeError, ValueError):
        value = default
    return max(1, min(value, available))


def is_sectional_attempt(attempt: dict[str, Any]) -> bool:
    return str(attempt.get("paper") or "").startswith("Sectional:")


def attempt_title(paper: Any) -> str:
    value = str(paper or "")
    if value == "Random":
        return "Full Mock"
    if value == "Sectional: CA Latest":
        return "CA Latest Mock"
    if value.startswith("Sectional:"):
        return value
    return f"Paper {value}"


def prepare_attempt_display(attempt: dict[str, Any]) -> None:
    attempt["title"] = attempt_title(attempt.get("paper"))
    attempt["is_sectional"] = is_sectional_attempt(attempt)
    attempt["date_display"], attempt["time_display"] = format_date_and_time(
        attempt.get("submitted_at")
    )
    short_date = attempt["date_display"].rsplit(" ", 1)[0]
    if len(short_date) > 1 and short_date[0] == "0" and short_date[1].isdigit():
        short_date = short_date[1:]
    attempt["submitted_display"] = (
        f"{short_date}, {attempt['time_display'].removesuffix(' IST')}"
    )
    attempt["duration_display"] = format_duration(attempt.get("elapsed_seconds"))
    attempt["question_id"] = str(attempt.get("_id") or "")


class MockSubmitPayload(BaseModel):
    answers: dict[str, int] = Field(default_factory=dict)
    marked: list[str] = Field(default_factory=list)
    elapsed_seconds: int | None = None
    question_ids: list[str] = Field(default_factory=list)


def _score_questions(questions: list[dict[str, Any]], answers: dict[str, int]):
    """Score fetched question docs. Official Tier-1 marking: +1 correct, -0.25 wrong, 0 unattempted."""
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
        chosen_raw = answers.get(qid)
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
                totals["score"] -= 0.25
                section["wrong"] += 1
                section["score"] -= 0.25
        review[qid] = {"scored": True, "correct": correct, "chosen": chosen}

    totals["score"] = round(totals["score"], 2)
    for section in sections:
        section["score"] = round(section["score"], 2)
    totals["accuracy"] = (
        round(totals["correct"] * 100 / totals["attempted"], 1) if totals["attempted"] else 0.0
    )
    return review, sections, totals


def build_attempt_details(
    questions: list[dict[str, Any]],
    review: dict[str, dict[str, Any]],
    marked: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Compact per-question snapshot so a finished mock can be reviewed later."""
    marked_set = set(marked or [])
    details: list[dict[str, Any]] = []
    for question in questions:
        qid = question["question_id"]
        result = review.get(qid, {})
        details.append(
            {
                "question_id": qid,
                "number": question.get("number"),
                "section": question.get("section") or "Other",
                "question": question.get("question") or "",
                "question_gu": question.get("question_gu"),
                "question_images": question.get("question_images") or [],
                "question_images_gu": question.get("question_images_gu") or [],
                "options": question.get("options") or [],
                "options_gu": question.get("options_gu"),
                "option_images": question.get("option_images") or [],
                "option_images_gu": question.get("option_images_gu") or [],
                "answer_index": question.get("answer_index"),
                "answer_letter": question.get("answer_letter"),
                "answer_text": question.get("answer_text"),
                "chosen": result.get("chosen"),
                "scored": bool(result.get("scored")),
                "marked": qid in marked_set,
                "note": question.get("note") or "",
                "has_images": bool(question.get("has_images")),
            }
        )
    return details


def _save_attempt(
    request: Request,
    paper_label: Any,
    totals: dict[str, Any],
    elapsed_seconds: Any,
    details: list[dict[str, Any]] | None = None,
    sections: list[dict[str, Any]] | None = None,
) -> None:
    current = get_current_user(request)
    if not current:
        return
    doc: dict[str, Any] = {
        "email": current["email"],
        "name": current["name"],
        "paper": paper_label,
        "score": totals["score"],
        "total": totals["total"],
        "correct": totals["correct"],
        "wrong": totals["wrong"],
        "unattempted": totals["unattempted"],
        "accuracy": totals["accuracy"],
        "elapsed_seconds": elapsed_seconds,
        "submitted_at": datetime.now(timezone.utc),
    }
    if details is not None:
        doc["details"] = details
    if sections is not None:
        doc["sections"] = sections
    try:
        attempts_col().insert_one(doc)
    except Exception:
        pass


@app.get("/api/ca-mock")
def api_ca_mock(count: int | None = None):
    """Timed CA Latest mock drawn only from the generated CA question bank."""
    projection = {"_id": 0}
    for field in ANSWER_FIELDS:
        projection[field] = 0
    available = available_ca_questions()
    wanted = clamp_question_count(count, 30, available)
    docs = list(
        questions_col().aggregate(
            [
                {"$match": {"section": CA_SECTION, "status": "active"}},
                {"$sample": {"size": wanted}},
                {"$project": projection},
            ]
        )
    )
    return {
        "paper": "ca",
        "mock": True,
        "exam": "GSSSB CCE Tier-1 — CA Latest Mock",
        "questionCount": wanted,
        "languages": ["en"],
        "totalQuestions": len(docs),
        "activeQuestions": len(docs),
        "ignoredQuestions": 0,
        "durationSeconds": section_duration_minutes(len(docs)) * 60,
        "sections": [
            {
                "name": CA_SECTION,
                "marks": len(docs),
                "question_count": len(docs),
                "questions": docs,
            }
        ],
    }


@app.post("/api/ca-mock/submit")
def submit_ca_mock(payload: MockSubmitPayload, request: Request):
    ids = list(dict.fromkeys(payload.question_ids or list(payload.answers.keys())))
    if not ids:
        raise HTTPException(status_code=400, detail="No questions to score.")
    questions = list(
        questions_col().find({"question_id": {"$in": ids}, "section": CA_SECTION})
    )
    review, sections, totals = _score_questions(questions, payload.answers)
    _save_attempt(
        request,
        "Sectional: CA Latest",
        totals,
        payload.elapsed_seconds,
        details=build_attempt_details(questions, review, payload.marked),
        sections=sections,
    )
    return {
        "paper": "ca",
        "elapsedSeconds": payload.elapsed_seconds,
        "result": {**totals, "sections": sections},
        "review": review,
    }


@app.get("/api/mock")
def api_mock(section: str = "", count: int | None = None):
    if section == CA_SECTION:
        return api_ca_mock(count)
    projection = {"_id": 0}
    for field in ANSWER_FIELDS:
        projection[field] = 0

    single = get_sectional_spec(section) if section else None
    if section and single is None:
        raise HTTPException(status_code=400, detail="Unknown section.")

    if single:
        available = available_section_questions(single["name"], single["question_count"])
        wanted = clamp_question_count(count, single["question_count"], available)
        docs = list(
            questions_col().aggregate(
                [
                    {"$match": {"section": single["name"], "status": "active"}},
                    {"$sample": {"size": wanted}},
                    {"$project": projection},
                ]
            )
        )
        return {
            "paper": "sectional",
            "mock": True,
            "exam": "GSSSB CCE Tier-1 — Sectional Mock: " + single["name"],
            "section": single["name"],
            "questionCount": wanted,
            "languages": ["en", "gu"],
            "totalQuestions": len(docs),
            "activeQuestions": len(docs),
            "ignoredQuestions": 0,
            "durationSeconds": section_duration_minutes(wanted) * 60,
            "sections": [
                {
                    "name": single["name"],
                    "marks": single["marks"],
                    "question_count": len(docs),
                    "questions": docs,
                }
            ],
        }

    sections = []
    total = 0
    for spec in MOCK_BLUEPRINT:
        docs = list(
            questions_col().aggregate(
                [
                    {"$match": {"section": spec["name"], "status": "active"}},
                    {"$sample": {"size": spec["question_count"]}},
                    {"$project": projection},
                ]
            )
        )
        total += len(docs)
        sections.append(
            {
                "name": spec["name"],
                "marks": spec["marks"],
                "question_count": len(docs),
                "questions": docs,
            }
        )

    return {
        "paper": "random",
        "mock": True,
        "exam": "GSSSB CCE Tier-1 — Random Mock",
        "languages": ["en", "gu"],
        "totalQuestions": total,
        "activeQuestions": total,
        "ignoredQuestions": 0,
        "durationSeconds": DURATION_SECONDS,
        "sections": sections,
    }


@app.post("/api/mock/submit")
def submit_mock(payload: MockSubmitPayload, request: Request, section: str = ""):
    if section == CA_SECTION:
        return submit_ca_mock(payload, request)
    spec = get_sectional_spec(section) if section else None
    if section and spec is None:
        raise HTTPException(status_code=400, detail="Unknown section.")
    ids = list(dict.fromkeys(payload.question_ids or list(payload.answers.keys())))
    if not ids:
        raise HTTPException(status_code=400, detail="No questions to score.")
    questions = list(questions_col().find({"question_id": {"$in": ids}}))
    review, sections, totals = _score_questions(questions, payload.answers)
    _save_attempt(
        request,
        "Sectional: " + spec["name"] if spec else "Random",
        totals,
        payload.elapsed_seconds,
        details=build_attempt_details(questions, review, payload.marked),
        sections=sections,
    )
    return {
        "paper": "sectional" if spec else "random",
        "elapsedSeconds": payload.elapsed_seconds,
        "result": {**totals, "sections": sections},
        "review": review,
    }
