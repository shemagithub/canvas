from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
LOCAL_UPLOAD_ROOT = ROOT_DIR / "local_uploads"
load_dotenv(ROOT_DIR / '.env')

import base64
import html as html_lib
import os
import re
import secrets
import socket
from contextlib import asynccontextmanager
import csv as _csv
import io
import uuid
import jwt
import bcrypt
import logging
import json
from urllib.parse import quote, urlparse
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional, Dict, Any, Literal, Tuple, Set

from pymysql.err import (
    Error as PyMySQLError,
    InterfaceError as PyMySQLInterfaceError,
    OperationalError as PyMySQLOperationalError,
    ProgrammingError as PyMySQLProgrammingError,
)

from fastapi import FastAPI, APIRouter, HTTPException, Request, Response, Depends, Query, UploadFile, File, Header
from fastapi.responses import RedirectResponse, StreamingResponse


def _missing_a2wsgi_wsgi_handler(environ, start_response):
    msg = (
        "WSGI: install a2wsgi in this virtualenv and restart:\n"
        "  pip install 'a2wsgi==1.10.10'\n"
        "Prefer startup file passenger_wsgi.py + callable application.\n"
    ).encode("utf-8", errors="replace")
    start_response(
        "500 Internal Server Error",
        [("Content-Type", "text/plain; charset=utf-8"), ("Content-Length", str(len(msg)))],
    )
    return [msg]
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.cors import CORSMiddleware
import aiomysql
from pydantic import BaseModel, Field, EmailStr, ConfigDict, field_validator, model_validator
import smtplib
import ssl
from email.message import EmailMessage
import requests

# ---------- App (FastAPI instance created after seed helpers; see lifespan below) ----------
api_router = APIRouter(prefix="/api")

JWT_ALGORITHM = "HS256"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---------- MySQL (env: MYSQL_HOST, MYSQL_PORT, MYSQL_USER, MYSQL_PASSWORD, MYSQL_DATABASE or DB_NAME) ----------
_mysql_pool: Optional[aiomysql.Pool] = None
_startup_db_ready = False
_startup_error: Optional[str] = None

DOCUMENT_TABLES = frozenset({
    "vehicles", "bookings", "customers", "drivers", "branches", "maintenance",
    "payments", "promotions", "reviews", "blogs", "tickets", "notifications",
    "cms_pages", "vehicle_inspections", "team_members", "testimonials", "contact_messages",
    "marketing_services", "marketing_destinations", "destination_bookings", "fleet_subscribers",
})


def _mysql_db_name() -> str:
    return os.environ.get("MYSQL_DATABASE") or os.environ.get("DB_NAME", "carrental")


def _mysql_connect_host_and_socket() -> Tuple[str, Optional[str]]:
    """
    Return (host, unix_socket) for aiomysql.

    cPanel / shared hosting: MYSQL_HOST=localhost often means a **Unix socket** only; aiomysql
    uses TCP by default and then fails or behaves oddly. Prefer:

    - `MYSQL_UNIX_SOCKET=/path/to/mysql.sock` (from cPanel “Connection strings”) → TCP not used for host.
    - Else if host is `localhost` and `MYSQL_USE_LOCALHOST_SOCKET` is not set → use `127.0.0.1` (TCP loopback).
    If MySQL user is only `user@localhost` (not `user@127.0.0.1`), set `MYSQL_USE_LOCALHOST_SOCKET=1` and
    configure `MYSQL_UNIX_SOCKET`, or add a MySQL user/host for 127.0.0.1 in cPanel.
    """
    raw = (os.environ.get("MYSQL_HOST") or "localhost").strip()
    sock = (os.environ.get("MYSQL_UNIX_SOCKET") or "").strip()
    use_socket_host = os.environ.get("MYSQL_USE_LOCALHOST_SOCKET", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    if sock:
        return "localhost", sock
    if raw.lower() in ("localhost", "::1") and not use_socket_host:
        return "127.0.0.1", None
    return raw, None


def _validate_mysql_env() -> None:
    host = (os.environ.get("MYSQL_HOST") or "").strip()
    user = (os.environ.get("MYSQL_USER") or "").strip()
    if not host or not user:
        raise RuntimeError(
            "Missing MYSQL_HOST or MYSQL_USER. "
            "Create backend/.env (see backend) or set these in your host environment."
        )


# Browsers send Origin: http://localhost:3000 — list it explicitly; regex-only mode fails on some hosts / Starlette builds.
_CORS_DEV_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3001",
    "http://127.0.0.1:3001",
    "https://admin.novacarrentals.com",
    "https://www.admin.novacarrentals.com",
    "https://novacarrentals.com",
    "https://www.novacarrentals.com",
    "https://canvastoursafrica.com",
    "https://www.canvastoursafrica.com",
    "https://admin.canvastoursafrica.com",
    "https://backend.canvastoursafrica.com",

)

# Loose pattern (Starlette CORSMiddleware uses regex.match(origin)). Avoid over-strict \w hosts.
_CORS_ORIGIN_REGEX = r"(?i)^https?://[^\s]+$"

_cors_reflect_re = None  # compiled re for _CORS_ORIGIN_REGEX


def _cors_build() -> Tuple[List[str], Optional[str]]:
    """Return (explicit allow_origins, optional regex pattern for additional origins)."""
    raw = (os.environ.get("CORS_ORIGINS") or "*").strip()
    env_parts = [p.strip() for p in raw.split(",") if p.strip() and p.strip() != "*"]
    use_regex = raw == "" or "*" in raw.split(",") or (len(env_parts) == 0 and raw == "*")

    allow_origins: List[str] = []
    for o in _CORS_DEV_ORIGINS:
        if o not in allow_origins:
            allow_origins.append(o)
    for o in env_parts:
        if o not in allow_origins:
            allow_origins.append(o)

    if use_regex:
        return allow_origins, _CORS_ORIGIN_REGEX
    return allow_origins, None


def _cors_middleware_kwargs() -> Dict[str, Any]:
    """allow_credentials=True cannot use Origin *; echo request Origin via explicit list + optional regex."""
    allow_origins, rex = _cors_build()
    if rex:
        return {"allow_origins": allow_origins, "allow_origin_regex": rex}
    return {"allow_origins": allow_origins, "allow_origin_regex": None}


def _cors_reflect_origin(origin: Optional[str]) -> Optional[str]:
    """Origin string to reflect in Access-Control-Allow-Origin when allowed."""
    global _cors_reflect_re
    if not origin or not origin.strip():
        return None
    origin = origin.strip()
    allow_origins, rex_pat = _cors_build()
    if origin in allow_origins:
        return origin
    if rex_pat:
        if _cors_reflect_re is None:
            _cors_reflect_re = re.compile(rex_pat)
        if _cors_reflect_re.match(origin):
            return origin
    return None


class EnsureCORSMiddleware(BaseHTTPMiddleware):
    """Fallback: some proxies strip ACAO headers; ensure allowed Origins always get echoed."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        origin_h = request.headers.get("origin")
        if origin_h:
            refl = _cors_reflect_origin(origin_h)
            if refl and not response.headers.get("access-control-allow-origin"):
                response.headers["Access-Control-Allow-Origin"] = refl
                response.headers["Access-Control-Allow-Credentials"] = "true"
                if request.method.upper() == "OPTIONS":
                    response.headers.setdefault(
                        "Access-Control-Allow-Methods",
                        "GET, POST, PUT, PATCH, DELETE, OPTIONS",
                    )
                    req_hdr = request.headers.get("access-control-request-headers")
                    response.headers.setdefault(
                        "Access-Control-Allow-Headers",
                        req_hdr or "Authorization, Content-Type, Accept",
                    )
        return response


_PRODUCTION_HTTPS_HOST_SUFFIXES = ("canvastoursafrica.com", "novacarrentals.com")


def _force_https_public_base(url: str) -> str:
    """Ensure browser-facing URLs on production domains always use HTTPS."""
    u = str(url or "").strip()
    if not u.lower().startswith("http://"):
        return u
    try:
        host = (urlparse(u).hostname or "").lower()
    except Exception:
        return u
    if any(s in host for s in _PRODUCTION_HTTPS_HOST_SUFFIXES):
        return f"https://{u[7:]}"
    return u


def _sanitize_browser_url(url: Any) -> Optional[str]:
    """Normalize absolute URLs returned to browsers (http→https on production hosts)."""
    if url is None:
        return None
    s = str(url).strip()
    if not s:
        return None
    if s.lower().startswith("http://") or s.lower().startswith("https://"):
        return _force_https_public_base(s)
    return s


# 16×16 brand-red favicon — some WSGI/Apache stacks mishandle empty 204 favicon replies.
_FAVICON_ICO_BYTES = base64.b64decode(
    "AAABAAEAEBAAAAEAIABoBAAAFgAAACgAAAAQAAAAIAAAAAEAIAAAAAAAQAQAAAAAAAAAAAAAAAAAAAAAAAAAAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=="
)


def _favicon_response() -> Response:
    return Response(
        content=_FAVICON_ICO_BYTES,
        media_type="image/vnd.microsoft.icon",
        headers={"Cache-Control": "public, max-age=86400"},
    )


def _wsgi_path_info(environ: Dict[str, Any]) -> str:
    """PATH_INFO as seen by the app (some Apache/LiteSpeed setups use REDIRECT_URL)."""
    path = (environ.get("PATH_INFO") or environ.get("REDIRECT_URL") or "").split("?")[0]
    return path or "/"


def _wsgi_favicon_response(environ: Dict[str, Any], start_response) -> List[bytes]:
    """Plain WSGI favicon — bypasses ASGI/a2wsgi so browsers never hit a 500 on /favicon.ico."""
    body = _FAVICON_ICO_BYTES
    start_response(
        "200 OK",
        [
            ("Content-Type", "image/vnd.microsoft.icon"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "public, max-age=86400"),
        ],
    )
    return [body]


def _wrap_wsgi_favicon(inner_app):
    """Intercept /favicon.ico at the WSGI boundary (Passenger/cPanel) before ASGIMiddleware."""

    def application(environ, start_response):
        if (
            environ.get("REQUEST_METHOD", "GET").upper() == "GET"
            and _wsgi_path_info(environ) == "/favicon.ico"
        ):
            return _wsgi_favicon_response(environ, start_response)
        return inner_app(environ, start_response)

    return application


def _request_host_lower(request: Request) -> str:
    return (
        request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    ).split(",")[0].strip().lower()


def _is_tls_request(request: Request) -> bool:
    """Detect HTTPS client connections (including behind LiteSpeed / cPanel)."""
    xf = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if xf == "https":
        return True
    if xf == "http":
        return False
    if (request.url.scheme or "").lower() == "https":
        return True
    if str(request.headers.get("x-forwarded-ssl", "")).lower() in ("1", "on"):
        return True
    return False


class ProxySchemeMiddleware(BaseHTTPMiddleware):
    """Honor X-Forwarded-Proto so generated URLs use https:// on production API hosts."""

    async def dispatch(self, request: Request, call_next):
        host = _request_host_lower(request)
        proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        if proto in ("http", "https"):
            request.scope["scheme"] = proto
        elif any(s in host for s in _PRODUCTION_HTTPS_HOST_SUFFIXES):
            request.scope["scheme"] = "https"
        return await call_next(request)


class ForceHttpsMiddleware(BaseHTTPMiddleware):
    """Redirect HTTP→HTTPS on production API hosts (fixes mixed-content / frame errors)."""

    async def dispatch(self, request: Request, call_next):
        host = _request_host_lower(request)
        on_production = any(s in host for s in _PRODUCTION_HTTPS_HOST_SUFFIXES)
        if on_production and not _is_tls_request(request):
            target = str(request.url).replace("http://", "https://", 1)
            return RedirectResponse(target, status_code=301)
        response = await call_next(request)
        if on_production:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
            response.headers.setdefault("Content-Security-Policy", "upgrade-insecure-requests")
        return response


def _json_dumps(obj: Any) -> str:
    return json.dumps(obj, default=str)


def _json_loads(raw: Any) -> Dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    if isinstance(raw, str):
        return json.loads(raw)
    return json.loads(str(raw))


def _iso_to_naive_utc(ts: str) -> datetime:
    s = str(ts).replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _table_ts_iso(val: Any) -> Optional[str]:
    """Normalize MySQL DATETIME / ISO strings from table `created_at` / `updated_at` columns."""
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            return val.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
        return val.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    s = str(val).strip()
    return s or None


def _doc_from_row(row: Any) -> Dict[str, Any]:
    """Merge `SELECT id, document, created_at, updated_at` into one document dict."""
    doc_id = row[0]
    doc = _json_loads(row[1])
    if doc.get("id") != doc_id:
        doc["id"] = doc_id
    if len(row) > 2 and row[2] is not None:
        doc.setdefault("created_at", _table_ts_iso(row[2]))
    if len(row) > 3 and row[3] is not None:
        doc.setdefault("updated_at", _table_ts_iso(row[3]))
    return doc


async def mysql_get_pool() -> aiomysql.Pool:
    global _mysql_pool
    if _mysql_pool is None:
        _validate_mysql_env()
        pool_recycle = int(os.environ.get("MYSQL_POOL_RECYCLE", "3600"))
        pool_max = int(os.environ.get("MYSQL_POOL_MAX", "5"))
        connect_timeout = float(os.environ.get("MYSQL_CONNECT_TIMEOUT", "10"))
        host, unix_socket = _mysql_connect_host_and_socket()
        pool_kw: Dict[str, Any] = dict(
            host=host,
            port=int(os.environ.get("MYSQL_PORT", "3306")),
            user=os.environ["MYSQL_USER"].strip(),
            password=os.environ.get("MYSQL_PASSWORD", ""),
            db=_mysql_db_name(),
            charset="utf8mb4",
            autocommit=True,
            minsize=1,
            maxsize=max(1, min(pool_max, 16)),
            pool_recycle=max(60, pool_recycle),
            connect_timeout=max(3.0, min(connect_timeout, 60.0)),
        )
        if unix_socket:
            pool_kw["unix_socket"] = unix_socket
        _mysql_pool = await aiomysql.create_pool(**pool_kw)
        logger.info(
            "mysql pool created (host=%s, unix_socket=%s, db=%s)",
            host,
            "yes" if unix_socket else "no",
            _mysql_db_name(),
        )
    return _mysql_pool


async def mysql_invalidate_pool() -> None:
    """Close the global pool so the next mysql_get_pool() creates a fresh one (recover from 'gone away')."""
    global _mysql_pool
    p = _mysql_pool
    _mysql_pool = None
    if p is not None:
        try:
            p.close()
            await p.wait_closed()
        except Exception:
            logger.exception("mysql_invalidate_pool: close failed")


def _mysql_is_duplicate_column_error(exc: BaseException, column: str) -> bool:
    msg = str(exc).lower()
    if "duplicate column" in msg and column.lower() in msg:
        return True
    args = getattr(exc, "args", ()) or ()
    if args and args[0] == 1060:
        return True
    return False


def _ddl_create_document_table(table: str) -> str:
    """DDL for JSON document collections (must match mysql_init_schema)."""
    idx_name = ("idx_" + table + "_created")[:64]
    return f"""
                CREATE TABLE IF NOT EXISTS `{table}` (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    document JSON NOT NULL,
                    created_at DATETIME(6) NOT NULL,
                    updated_at DATETIME(6) NOT NULL,
                    INDEX `{idx_name}` (created_at)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """


async def mysql_ensure_document_table(table: str) -> None:
    """Create a document table if missing (e.g. DB existed before new resources like team_members)."""
    if table not in DOCUMENT_TABLES:
        return
    pool = await mysql_get_pool()
    ddl = _ddl_create_document_table(table)
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(ddl)


async def mysql_repair_all_document_tables() -> None:
    """Idempotent CREATE IF NOT EXISTS for every document table (upgrade / missed DDL on live DB)."""
    for tbl in sorted(DOCUMENT_TABLES):
        await mysql_ensure_document_table(tbl)


def _mysql_errno_from_error(exc: BaseException) -> Optional[int]:
    args = getattr(exc, "args", None)
    if not args:
        return None
    try:
        return int(args[0])
    except (TypeError, ValueError):
        return None


def _mysql_is_unknown_column_mysql(exc: BaseException, column: str) -> bool:
    """MySQL ER_BAD_FIELD_ERROR 1054 — pymysql often raises OperationalError (not ProgrammingError)."""
    if _mysql_errno_from_error(exc) != 1054:
        return False
    return column.lower() in str(exc).lower()


def _mysql_is_no_such_table(exc: BaseException, table: str) -> bool:
    """True if exc (or chained __cause__ / __context__) is MySQL unknown table for `table`."""
    if table not in DOCUMENT_TABLES:
        return False
    visited: set = set()

    def inspect(e: Optional[BaseException]) -> bool:
        if e is None or id(e) in visited:
            return False
        visited.add(id(e))
        if inspect(getattr(e, "__cause__", None)):
            return True
        ctx = getattr(e, "__context__", None)
        if ctx is not getattr(e, "__cause__", None) and inspect(ctx):
            return True
        if _mysql_errno_from_error(e) == 1146:
            return True
        if isinstance(e, PyMySQLError):
            msg = str(e).lower()
            if ("doesn't exist" in msg or "does not exist" in msg) and table in str(e):
                return True
        return False

    return inspect(exc)


async def _mysql_retry_on_missing_table(table: str, op):
    """Run op(); on unknown-table errors, CREATE IF NOT EXISTS and retry once."""
    try:
        return await op()
    except Exception as e:
        if not _mysql_is_no_such_table(e, table):
            raise
        logger.warning("mysql: repairing missing document table %r", table)
        try:
            await mysql_ensure_document_table(table)
        except Exception:
            logger.exception("mysql: CREATE IF NOT EXISTS failed for table %r", table)
            raise
        return await op()


async def _mysql_users_ensure_phone_column(cur) -> None:
    """Add users.phone for sign-up / profile (idempotent). Raises if migration cannot be applied."""
    try:
        await cur.execute(
            """
            SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'users' AND COLUMN_NAME = 'phone'
            """
        )
        row = await cur.fetchone()
        cnt = int(row[0] if row is not None else 0)
        if cnt == 0:
            await cur.execute(
                "ALTER TABLE users ADD COLUMN phone VARCHAR(64) NULL DEFAULT NULL AFTER name"
            )
            logger.info("mysql: added column users.phone")
    except Exception as e:
        if _mysql_is_duplicate_column_error(e, "phone"):
            return
        logger.exception("mysql: could not ensure users.phone column")
        raise


async def mysql_ensure_users_phone_runtime() -> None:
    """Run users.phone migration outside init (e.g. after a 1054 Unknown column on SELECT)."""
    pool = await mysql_get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await _mysql_users_ensure_phone_column(cur)


async def _mysql_users_ensure_avatar_column(cur) -> None:
    """Add users.avatar_url for profile photo (idempotent)."""
    try:
        await cur.execute(
            """
            SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'users' AND COLUMN_NAME = 'avatar_url'
            """
        )
        row = await cur.fetchone()
        cnt = int(row[0] if row is not None else 0)
        if cnt == 0:
            await cur.execute(
                "ALTER TABLE users ADD COLUMN avatar_url VARCHAR(512) NULL DEFAULT NULL AFTER phone"
            )
            logger.info("mysql: added column users.avatar_url")
    except Exception as e:
        if _mysql_is_duplicate_column_error(e, "avatar_url"):
            return
        logger.exception("mysql: could not ensure users.avatar_url column")
        raise


async def mysql_ensure_users_avatar_runtime() -> None:
    pool = await mysql_get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await _mysql_users_ensure_avatar_column(cur)


async def mysql_init_schema() -> None:
    pool = await mysql_get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    email VARCHAR(255) NOT NULL,
                    password_hash VARCHAR(255) NOT NULL,
                    name VARCHAR(255) NOT NULL,
                    role VARCHAR(64) NOT NULL,
                    created_at VARCHAR(64) NOT NULL,
                    UNIQUE KEY ux_users_email (email)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)
            await _mysql_users_ensure_phone_column(cur)
            await _mysql_users_ensure_avatar_column(cur)
            await cur.execute("""
                CREATE TABLE IF NOT EXISTS activity_logs (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    actor VARCHAR(255) NOT NULL,
                    action VARCHAR(255) NOT NULL,
                    target TEXT,
                    meta JSON NULL,
                    timestamp VARCHAR(64) NOT NULL,
                    ts_sort DATETIME(6) NOT NULL,
                    INDEX idx_activity_ts (ts_sort)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)
            await cur.execute("""
                CREATE TABLE IF NOT EXISTS files (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    storage_path VARCHAR(512) NOT NULL,
                    original_filename VARCHAR(512) NULL,
                    content_type VARCHAR(128) NULL,
                    size BIGINT NULL,
                    uploaded_by VARCHAR(255) NULL,
                    is_deleted TINYINT(1) NOT NULL DEFAULT 0,
                    created_at VARCHAR(64) NOT NULL,
                    INDEX idx_files_path (storage_path)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)
            await cur.execute("""
                CREATE TABLE IF NOT EXISTS settings (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    document JSON NOT NULL
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)
            for tbl in DOCUMENT_TABLES:
                await cur.execute(_ddl_create_document_table(tbl))


async def mysql_close() -> None:
    global _mysql_pool
    if _mysql_pool is not None:
        _mysql_pool.close()
        await _mysql_pool.wait_closed()
        _mysql_pool = None


async def _mysql_user_fetch_one(where_sql: str, param: Any, exclude_password: bool) -> Optional[Dict[str, Any]]:
    """Load one user row; retries on stale pool / missing profile columns (phone, avatar_url)."""
    sql = (
        "SELECT id, email, password_hash, name, phone, avatar_url, role, created_at FROM users WHERE "
        + where_sql
    )
    phone_migration_tried = False
    avatar_migration_tried = False
    for attempt in range(5):
        try:
            pool = await mysql_get_pool()
            async with pool.acquire() as conn:
                async with conn.cursor(aiomysql.DictCursor) as cur:
                    await cur.execute(sql, (param,))
                    row = await cur.fetchone()
            if not row:
                return None
            d = dict(row)
            if exclude_password:
                d.pop("password_hash", None)
            return d
        except (PyMySQLProgrammingError, PyMySQLOperationalError, PyMySQLInterfaceError) as e:
            if _mysql_is_unknown_column_mysql(e, "phone") and not phone_migration_tried:
                phone_migration_tried = True
                logger.warning("mysql: users.phone missing (errno 1054) — applying ALTER TABLE")
                await mysql_ensure_users_phone_runtime()
                continue
            if _mysql_is_unknown_column_mysql(e, "avatar_url") and not avatar_migration_tried:
                avatar_migration_tried = True
                logger.warning("mysql: users.avatar_url missing (errno 1054) — applying ALTER TABLE")
                await mysql_ensure_users_avatar_runtime()
                continue
            if isinstance(e, PyMySQLProgrammingError):
                raise
            if isinstance(e, PyMySQLOperationalError) and _mysql_errno_from_error(e) == 1054:
                raise
            logger.warning(
                "mysql user fetch: connection error (attempt %s/5): %s",
                attempt + 1,
                e,
            )
            await mysql_invalidate_pool()
            if attempt >= 4:
                raise
            continue
    return None


async def mysql_user_find_by_id(user_id: str, exclude_password: bool = False) -> Optional[Dict[str, Any]]:
    return await _mysql_user_fetch_one("id = %s", user_id, exclude_password)


async def mysql_user_find_by_email(email: str, exclude_password: bool = False) -> Optional[Dict[str, Any]]:
    return await _mysql_user_fetch_one("email = %s", email, exclude_password)


async def mysql_user_insert(doc: Dict[str, Any]) -> None:
    pool = await mysql_get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """INSERT INTO users (id, email, password_hash, name, phone, avatar_url, role, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    doc["id"],
                    doc["email"],
                    doc["password_hash"],
                    doc["name"],
                    doc.get("phone"),
                    doc.get("avatar_url"),
                    doc["role"],
                    doc["created_at"],
                ),
            )


async def mysql_user_update_password(email: str, password_hash: str) -> None:
    pool = await mysql_get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("UPDATE users SET password_hash = %s WHERE email = %s", (password_hash, email))


async def mysql_user_apply_patch(user_id: str, patch: Dict[str, Any]) -> None:
    """Update allowed columns on `users` (keys must be name, phone, and/or avatar_url)."""
    allowed = ("name", "phone", "avatar_url")
    cols = []
    vals: List[Any] = []
    for k in allowed:
        if k not in patch:
            continue
        cols.append(f"{k} = %s")
        vals.append(patch[k])
    if not cols:
        return
    vals.append(user_id)
    sql = "UPDATE users SET " + ", ".join(cols) + " WHERE id = %s"
    pool = await mysql_get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(sql, vals)


async def mysql_users_list(limit: int = 500) -> List[Dict[str, Any]]:
    pool = await mysql_get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id, email, name, phone, avatar_url, role, created_at FROM users ORDER BY email LIMIT %s",
                (limit,),
            )
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def mysql_activity_insert(actor: str, action: str, target: str, meta: Dict[str, Any], ts: str) -> None:
    pool = await mysql_get_pool()
    log_id = str(uuid.uuid4())
    ts_sort = _iso_to_naive_utc(ts)
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """INSERT INTO activity_logs (id, actor, action, target, meta, timestamp, ts_sort)
                VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (log_id, actor, action, target, _json_dumps(meta), ts, ts_sort),
            )


async def mysql_activity_list(limit: int) -> List[Dict[str, Any]]:
    pool = await mysql_get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id, actor, action, target, meta, timestamp FROM activity_logs ORDER BY ts_sort DESC LIMIT %s",
                (limit,),
            )
            rows = await cur.fetchall()
    out: List[Dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        m = d.get("meta")
        if m is not None and not isinstance(m, dict):
            d["meta"] = _json_loads(m)
        elif m is None:
            d["meta"] = {}
        out.append(d)
    return out


async def mysql_doc_insert(table: str, doc: Dict[str, Any]) -> None:
    if table not in DOCUMENT_TABLES:
        raise ValueError("invalid table")
    pool = await mysql_get_pool()
    params = (
        doc["id"],
        _json_dumps(doc),
        _iso_to_naive_utc(doc["created_at"]),
        _iso_to_naive_utc(doc["updated_at"]),
    )

    async def op():
        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"INSERT INTO `{table}` (id, document, created_at, updated_at) VALUES (%s, %s, %s, %s)",
                    params,
                )

    await _mysql_retry_on_missing_table(table, op)


async def mysql_doc_insert_many(table: str, docs: List[Dict[str, Any]]) -> None:
    if table not in DOCUMENT_TABLES or not docs:
        return
    pool = await mysql_get_pool()
    rows = [
        (d["id"], _json_dumps(d), _iso_to_naive_utc(d["created_at"]), _iso_to_naive_utc(d["updated_at"]))
        for d in docs
    ]

    async def op():
        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.executemany(
                    f"INSERT INTO `{table}` (id, document, created_at, updated_at) VALUES (%s, %s, %s, %s)",
                    rows,
                )

    await _mysql_retry_on_missing_table(table, op)


async def mysql_doc_find_one(table: str, item_id: str) -> Optional[Dict[str, Any]]:
    if table not in DOCUMENT_TABLES:
        raise ValueError("invalid table")
    pool = await mysql_get_pool()

    async def op():
        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                # Primary lookup by the table PK.
                await cur.execute(
                    f"SELECT id, document, created_at, updated_at FROM `{table}` WHERE id = %s",
                    (item_id,),
                )
                row = await cur.fetchone()

                # Compatibility fallback: some legacy data stored the id only inside document JSON.
                if not row:
                    await cur.execute(
                        f"""
                        SELECT id, document, created_at, updated_at
                        FROM `{table}`
                        WHERE JSON_UNQUOTE(JSON_EXTRACT(document, '$.id')) <=> %s
                        LIMIT 1
                        """,
                        (str(item_id),),
                    )
                    row = await cur.fetchone()
        if not row:
            return None
        return _doc_from_row(row)

    return await _mysql_retry_on_missing_table(table, op)


async def mysql_doc_list(
    table: str,
    limit: int,
    status: Optional[str] = None,
    eq_filters: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    if table not in DOCUMENT_TABLES:
        raise ValueError("invalid table")
    pool = await mysql_get_pool()
    parts: List[str] = []
    params: List[Any] = []
    if status:
        parts.append("JSON_UNQUOTE(JSON_EXTRACT(document, '$.status')) <=> %s")
        params.append(status)
    if eq_filters:
        for k, v in eq_filters.items():
            parts.append(f"JSON_UNQUOTE(JSON_EXTRACT(document, '$.{k}')) <=> %s")
            params.append(str(v))
    clause = (" WHERE " + " AND ".join(parts)) if parts else ""
    sql = f"SELECT id, document, created_at, updated_at FROM `{table}`{clause} ORDER BY updated_at DESC LIMIT %s"
    params.append(limit)
    qparams = tuple(params)

    async def op():
        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(sql, qparams)
                fetched = await cur.fetchall()
        out: List[Dict[str, Any]] = []
        for r in fetched:
            try:
                out.append(_doc_from_row(r))
            except (json.JSONDecodeError, TypeError, ValueError) as je:
                logger.warning("mysql_doc_list %s: skipping row with invalid document JSON: %s", table, je)
        return out

    return await _mysql_retry_on_missing_table(table, op)


async def mysql_doc_count(table: str) -> int:
    if table not in DOCUMENT_TABLES:
        raise ValueError("invalid table")
    pool = await mysql_get_pool()

    async def op():
        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(f"SELECT COUNT(*) FROM `{table}`")
                row = await cur.fetchone()
        return int(row[0])

    return await _mysql_retry_on_missing_table(table, op)


async def mysql_doc_update(table: str, item_id: str, doc: Dict[str, Any]) -> int:
    if table not in DOCUMENT_TABLES:
        raise ValueError("invalid table")
    pool = await mysql_get_pool()
    uparams = (_json_dumps(doc), _iso_to_naive_utc(doc["updated_at"]), item_id)

    async def op():
        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"UPDATE `{table}` SET document = %s, updated_at = %s WHERE id = %s",
                    uparams,
                )
                return cur.rowcount

    return await _mysql_retry_on_missing_table(table, op)


async def mysql_doc_delete(table: str, item_id: str) -> int:
    if table not in DOCUMENT_TABLES:
        raise ValueError("invalid table")
    pool = await mysql_get_pool()

    async def op():
        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                # First try: delete by the table PK.
                await cur.execute(f"DELETE FROM `{table}` WHERE id = %s", (item_id,))
                n = cur.rowcount
                if n:
                    return n

                # Compatibility fallback: delete by legacy JSON `document.id`.
                await cur.execute(
                    f"""
                    DELETE FROM `{table}`
                    WHERE JSON_UNQUOTE(JSON_EXTRACT(document, '$.id')) <=> %s
                    """,
                    (str(item_id),),
                )
                return cur.rowcount

    return await _mysql_retry_on_missing_table(table, op)


async def mysql_file_insert(doc: Dict[str, Any]) -> None:
    pool = await mysql_get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """INSERT INTO files (id, storage_path, original_filename, content_type, size, uploaded_by, is_deleted, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    doc["id"],
                    doc["storage_path"],
                    doc.get("original_filename"),
                    doc["content_type"],
                    doc.get("size"),
                    doc.get("uploaded_by"),
                    0 if not doc.get("is_deleted") else 1,
                    doc["created_at"],
                ),
            )


async def mysql_file_find_by_path(path: str) -> Optional[Dict[str, Any]]:
    pool = await mysql_get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                """SELECT id, storage_path, original_filename, content_type, size, uploaded_by, is_deleted, created_at
                FROM files WHERE storage_path = %s AND is_deleted = 0""",
                (path,),
            )
            row = await cur.fetchone()
    return dict(row) if row else None


async def mysql_file_soft_delete(file_id: str) -> int:
    pool = await mysql_get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("UPDATE files SET is_deleted = 1 WHERE id = %s", (file_id,))
            return cur.rowcount


async def mysql_settings_get() -> Optional[Dict[str, Any]]:
    pool = await mysql_get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT document FROM settings WHERE id = %s", ("global",))
            row = await cur.fetchone()
    if not row:
        return None
    return _json_loads(row[0])


async def mysql_settings_upsert(doc: Dict[str, Any]) -> None:
    pool = await mysql_get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """INSERT INTO settings (id, document) VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE document = VALUES(document)""",
                ("global", _json_dumps(doc)),
            )


# ---------- Helpers ----------
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")

def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False

def get_jwt_secret() -> str:
    v = os.environ.get("JWT_SECRET")
    if v is None or not str(v).strip():
        raise HTTPException(
            status_code=500,
            detail="JWT_SECRET is not set on this server — add JWT_SECRET to the API .env (this is a configuration error, not a temporary outage).",
        )
    return str(v).strip()

def create_access_token(user_id: str, email: str) -> str:
    payload = {
        "sub": user_id, "email": email,
        "exp": datetime.now(timezone.utc) + timedelta(hours=12),
        "type": "access",
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGORITHM)

def create_refresh_token(user_id: str) -> str:
    payload = {
        "sub": user_id,
        "exp": datetime.now(timezone.utc) + timedelta(days=7),
        "type": "refresh",
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGORITHM)


def create_password_reset_token(user_id: str, email: str) -> str:
    payload = {
        "sub": user_id,
        "email": email.lower(),
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        "type": "password_reset",
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGORITHM)


def decode_password_reset_token(token: str) -> Dict[str, Any]:
    payload = jwt.decode(token, get_jwt_secret(), algorithms=[JWT_ALGORITHM])
    if payload.get("type") != "password_reset":
        raise HTTPException(status_code=400, detail="Invalid reset link.")
    return payload

def set_auth_cookies(response: Response, access: str, refresh: str):
    response.set_cookie("access_token", access, httponly=True, secure=False, samesite="lax", max_age=43200, path="/")
    response.set_cookie("refresh_token", refresh, httponly=True, secure=False, samesite="lax", max_age=604800, path="/")

async def get_current_user(request: Request) -> dict:
    token = request.cookies.get("access_token")
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = jwt.decode(token, get_jwt_secret(), algorithms=[JWT_ALGORITHM])
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Invalid token type")
        user = await mysql_user_find_by_id(payload["sub"], exclude_password=True)
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        return user
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

async def log_activity(actor: str, action: str, target: str = "", meta: Optional[dict] = None):
    await mysql_activity_insert(actor, action, target, meta or {}, now_iso())


_ALLOWED_REG_AVATAR_CT = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})


def _decode_registration_avatar_data_url(raw: Optional[str]) -> Tuple[bytes, str]:
    """Decode data:image/...;base64,... from the browser; raises ValueError if invalid."""
    s = (raw or "").strip()
    if not s:
        raise ValueError("empty")
    if len(s) > 700_000:
        raise ValueError("Profile image payload is too large")
    m = re.match(r"^data:(image/(?:jpeg|png|gif|webp));base64,([\s\S]+)$", s, re.IGNORECASE)
    if not m:
        raise ValueError("Profile image must be a data URL (JPEG, PNG, WebP, or GIF)")
    ct = m.group(1).lower()
    if ct not in _ALLOWED_REG_AVATAR_CT:
        raise ValueError("Unsupported image type for profile")
    b64 = re.sub(r"\s+", "", m.group(2))
    try:
        data = base64.b64decode(b64, validate=True)
    except Exception as err:
        raise ValueError("Invalid base64 image data") from err
    if len(data) > 600 * 1024:
        raise ValueError("Profile image must be 600 KB or smaller after decoding")
    return data, ct


async def _persist_registration_avatar(
    user_id: str,
    email: str,
    data: bytes,
    content_type: str,
) -> str:
    """Save bytes under local_uploads, register in files table; returns storage_path."""
    ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}.get(
        content_type,
        "bin",
    )
    storage_path = f"{APP_NAME}/user_avatars/{user_id}.{ext}"
    save_local_upload(storage_path, data)
    fid = str(uuid.uuid4())
    ts = now_iso()
    await mysql_file_insert(
        {
            "id": fid,
            "storage_path": storage_path,
            "original_filename": f"avatar.{ext}",
            "content_type": content_type,
            "size": len(data),
            "uploaded_by": email,
            "is_deleted": False,
            "created_at": ts,
        }
    )
    return storage_path


# ---------- Pydantic Models ----------
class LoginIn(BaseModel):
    email: EmailStr
    password: str

class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    name: str = Field(..., min_length=1, max_length=120)
    phone: str = Field(..., min_length=7, max_length=32)
    avatar_data_url: Optional[str] = Field(None, max_length=700000)


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    token: str = Field(..., min_length=10, max_length=4096)
    password: str = Field(..., min_length=8, max_length=128)


class FleetSubscribeIn(BaseModel):
    email: EmailStr
    name: Optional[str] = Field(None, max_length=120)
    alerts_vehicles: bool = True

class UserOut(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    email: str
    name: str
    role: str
    phone: Optional[str] = None
    avatar_url: Optional[str] = None


class MeProfilePatchIn(BaseModel):
    """Partial update for the signed-in user (marketing site profile)."""

    model_config = ConfigDict(extra="forbid")
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    phone: Optional[str] = Field(None, max_length=64)
    avatar_data_url: Optional[str] = Field(None, max_length=700000)

# Generic CRUD models use dict for flexibility
class VehicleIn(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    name: str
    brand: str
    model_name: str
    category: str = "Sedan"
    registration_number: str
    year: int = 2024
    fuel_type: str = "Petrol"
    transmission: str = "Automatic"
    seats: int = 5
    daily_rate: float = 50.0
    weekly_rate: Optional[float] = None
    monthly_rate: Optional[float] = None
    hourly_rate: Optional[float] = None
    discount_rate: Optional[float] = None
    deposit_amount: Optional[float] = None
    insurance_cost: Optional[float] = None
    extra_charges: Optional[float] = None
    driver_fee: Optional[float] = None
    late_return_fee: Optional[float] = None
    airport_pickup_fee: Optional[float] = None
    fuel_policy: Optional[str] = None
    status: str = "available"  # available|reserved|rented|maintenance|out_of_service
    mileage: float = 0.0
    image_url: Optional[str] = None
    image_front: Optional[str] = None
    image_back: Optional[str] = None
    image_side: Optional[str] = None
    image_interior: Optional[str] = None
    insurance_expiry: Optional[str] = None
    branch_id: Optional[str] = None
    features: List[str] = []
    comfort_features: List[str] = []
    safety_features: List[str] = []
    condition: str = "Excellent"
    gps_enabled: bool = False
    air_conditioning: bool = True
    bluetooth_usb: bool = False
    android_auto_carplay: bool = False
    backup_camera: bool = False
    parking_sensors: bool = False
    cruise_control: bool = False
    heated_seats: bool = False
    leather_seats: bool = False
    sunroof: bool = False
    child_seat_support: bool = False
    wifi_available: bool = False
    tracking_system: bool = False
    abs_brakes: bool = True
    airbags: bool = True
    stability_control: bool = False
    lane_assist: bool = False
    emergency_braking: bool = False
    tire_pressure_monitoring: bool = False
    security_alarm: bool = False
    engine_size: Optional[str] = None
    horsepower: Optional[int] = None
    fuel_consumption: Optional[str] = None
    doors: Optional[int] = None
    luggage_capacity: Optional[str] = None
    mileage_limit_per_day: Optional[float] = None
    cancellation_policy: Optional[str] = None
    smoking_policy: Optional[str] = None
    pets_policy: Optional[str] = None
    cross_border_policy: Optional[str] = None
    min_driver_age: Optional[int] = None
    license_requirements: Optional[str] = None
    id_requirements: Optional[str] = None
    international_license_policy: Optional[str] = None
    payment_methods: List[str] = []
    verified_vehicle: bool = False
    gallery_images: List[str] = []  # list of storage paths

class VehicleInspectionIn(BaseModel):
    vehicle_id: str
    inspector: str
    inspection_date: str
    overall_condition: str = "Good"  # Excellent|Good|Fair|Poor
    mileage: float = 0.0
    notes: str = ""
    issues_found: List[str] = []
    photo_paths: List[str] = []
    next_inspection_date: Optional[str] = None

class BookingIn(BaseModel):
    customer_id: str
    vehicle_id: str
    driver_id: Optional[str] = None
    pickup_date: str
    return_date: str
    pickup_location: str
    return_location: str
    total_amount: float = 0.0
    status: str = "pending"  # pending|confirmed|ongoing|completed|cancelled
    payment_status: str = "pending"
    notes: Optional[str] = None


class DestinationBookingIn(BaseModel):
    """Admin CRUD for public marketing destination package bookings."""

    destination_id: str = Field(..., min_length=1, max_length=80)
    customer_id: Optional[str] = Field(None, max_length=80)
    travel_date: str = Field(..., min_length=8, max_length=40)
    party_size: int = Field(default=1, ge=1, le=50)
    total_amount: float = 0.0
    price_snapshot: Optional[float] = None
    price_currency_snapshot: Optional[str] = "USD"
    price_suffix_snapshot: Optional[str] = "/person"
    destination_title_snapshot: Optional[str] = None
    destination_slug_snapshot: Optional[str] = None
    status: str = "pending"
    payment_status: str = "pending"
    notes: Optional[str] = None
    guest_email_snapshot: Optional[str] = None
    guest_name_snapshot: Optional[str] = None
    guest_phone_snapshot: Optional[str] = None
    source: Optional[str] = "admin"


class CustomerIn(BaseModel):
    full_name: str
    email: EmailStr
    phone: str
    license_number: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    country: Optional[str] = None
    emergency_contact: Optional[str] = None
    is_blacklisted: bool = False
    loyalty_points: int = 0
    wallet_balance: float = 0.0

class DriverIn(BaseModel):
    full_name: str
    phone: str
    email: Optional[EmailStr] = None
    license_number: str
    is_available: bool = True
    salary: float = 0.0
    rating: float = 4.5
    trips_completed: int = 0
    branch_id: Optional[str] = None

class BranchIn(BaseModel):
    name: str
    city: str
    address: str
    manager: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    is_pickup: bool = True
    is_return: bool = True
    lat: Optional[float] = None
    lng: Optional[float] = None

class MaintenanceIn(BaseModel):
    vehicle_id: str
    type: str  # oil_change|tire|repair|inspection|other
    description: str
    cost: float = 0.0
    scheduled_date: str
    completed_date: Optional[str] = None
    status: str = "scheduled"
    garage: Optional[str] = None

class PaymentIn(BaseModel):
    booking_id: Optional[str] = None
    customer_id: Optional[str] = None
    amount: float
    method: str = "card"  # card|cash|bank_transfer|mobile_money
    type: str = "payment"  # payment|deposit|refund
    status: str = "completed"
    reference: Optional[str] = None

class PromotionIn(BaseModel):
    code: str
    description: str
    discount_percent: float = 0.0
    discount_amount: float = 0.0
    valid_from: str
    valid_until: str
    is_active: bool = True
    usage_limit: int = 100
    used_count: int = 0

class ReviewIn(BaseModel):
    customer_id: str
    vehicle_id: Optional[str] = None
    rating: float
    comment: str
    is_approved: bool = False
    is_hidden: bool = False

class BlogIn(BaseModel):
    title: str
    slug: str
    category: str = "General"
    tags: List[str] = []
    content: str
    seo_title: Optional[str] = None
    seo_description: Optional[str] = None
    cover_image: Optional[str] = None
    is_published: bool = False
    author: str = "Admin"

    @field_validator("slug", mode="before")
    @classmethod
    def _normalize_slug(cls, v: Any, info) -> str:
        raw = str(v or "").strip()
        title = ""
        if hasattr(info, "data") and isinstance(info.data, dict):
            title = str(info.data.get("title") or "").strip()
        s = re.sub(r"[^\w\s-]", "", (raw or title).lower())
        s = re.sub(r"[-\s]+", "-", s).strip("-")
        return (s[:160] or "post")

class TicketIn(BaseModel):
    subject: str
    customer_email: str
    description: str
    priority: str = "medium"  # low|medium|high
    status: str = "open"  # open|in_progress|resolved|closed

class NotificationIn(BaseModel):
    type: str  # booking|payment|maintenance|system
    title: str
    message: str
    channel: str = "in_app"  # in_app|email|sms|whatsapp
    is_read: bool = False

class CMSPageIn(BaseModel):
    key: str  # about|service|destinations|contact|faq|privacy|terms|home_hero (legacy demos may still have "services")
    title: str
    content: str
    seo_title: Optional[str] = None
    seo_description: Optional[str] = None
    is_published: bool = True


class TeamMemberIn(BaseModel):
    full_name: str
    role: str = ""
    email: Optional[str] = None
    phone: Optional[str] = None
    bio: str = ""
    photo_path: Optional[str] = None
    display_order: int = 0
    is_visible: bool = True


class TestimonialIn(BaseModel):
    """Public marketing quotes (name, quote, headshot, star rating)."""

    name: str
    testimonial: str
    profile_image: Optional[str] = None
    rating: int = Field(default=5, ge=1, le=5)
    display_order: int = 0
    is_visible: bool = True


class MarketingServiceIn(BaseModel):
    """Marketing site /service cards (title + body); managed via authenticated CRUD."""

    title: str = Field(..., min_length=1, max_length=400)
    body: str = Field(default="", max_length=12000)
    display_order: int = 0
    is_published: bool = True


class MarketingDestinationIn(BaseModel):
    """Rwanda tourism destination packages for the marketing /destinations page."""

    title: str = Field(..., min_length=1, max_length=400)
    slug: Optional[str] = Field(None, max_length=120)
    description: str = Field(default="", max_length=12000)
    location: str = Field(default="", max_length=300)
    duration: str = Field(default="", max_length=120)
    highlights: str = Field(
        default="",
        max_length=8000,
        description="One highlight per line (shown as bullets on the website).",
    )
    price_amount: float = Field(default=0, ge=0)
    price_amount_max: Optional[float] = Field(
        default=None,
        ge=0,
        description="Optional upper price for a range (e.g. 120 when price_amount is 100).",
    )
    price_currency: Literal["USD"] = "USD"
    price_suffix: str = Field(default="/person", max_length=40)
    cover_image: Optional[str] = None
    video_url: Optional[str] = Field(None, max_length=2048)
    display_order: int = 0
    is_published: bool = True

    @field_validator("price_currency", mode="before")
    @classmethod
    def _force_usd_currency(cls, v: Any) -> str:
        return "USD"

    @model_validator(mode="after")
    def _validate_price_range(self) -> "MarketingDestinationIn":
        if self.price_amount_max is not None and self.price_amount_max > 0:
            if self.price_amount_max < self.price_amount:
                raise ValueError("price_amount_max must be greater than or equal to price_amount")
        else:
            self.price_amount_max = None
        return self

    @field_validator("slug", mode="before")
    @classmethod
    def _normalize_slug(cls, v: Any, info) -> str:
        raw = str(v or "").strip()
        title = ""
        if hasattr(info, "data") and isinstance(info.data, dict):
            title = str(info.data.get("title") or "").strip()
        s = re.sub(r"[^\w\s-]", "", (raw or title).lower())
        s = re.sub(r"[-\s]+", "-", s).strip("-")
        return (s[:80] or "destination")


class PublicDestinationBookingIn(BaseModel):
    """Public marketing-site booking for a Rwanda destination package (no auth)."""

    destination_id: str = Field(..., min_length=1, max_length=80)
    travel_date: str = Field(..., min_length=8, max_length=40, description="YYYY-MM-DD")
    party_size: int = Field(default=1, ge=1, le=50)
    guest_full_name: str = Field(..., min_length=1, max_length=200)
    guest_email: EmailStr
    guest_phone: str = Field(..., min_length=5, max_length=48)
    notes: Optional[str] = Field(None, max_length=4000)


class MyVehicleBookingUpdateIn(BaseModel):
    """Authenticated guest updates for a pending vehicle rental booking."""

    pickup_date: Optional[str] = Field(None, min_length=8, max_length=40)
    return_date: Optional[str] = Field(None, min_length=8, max_length=40)
    pickup_branch_id: Optional[str] = Field(None, max_length=80)
    return_branch_id: Optional[str] = Field(None, max_length=80)
    return_same: Optional[bool] = None
    notes: Optional[str] = Field(None, max_length=4000)
    guest_full_name: Optional[str] = Field(None, min_length=1, max_length=200)
    guest_phone: Optional[str] = Field(None, min_length=5, max_length=48)
    status: Optional[Literal["cancelled"]] = None


class MyDestinationBookingUpdateIn(BaseModel):
    """Authenticated guest updates for a pending destination package booking."""

    travel_date: Optional[str] = Field(None, min_length=8, max_length=40)
    party_size: Optional[int] = Field(None, ge=1, le=50)
    notes: Optional[str] = Field(None, max_length=4000)
    guest_full_name: Optional[str] = Field(None, min_length=1, max_length=200)
    guest_phone: Optional[str] = Field(None, min_length=5, max_length=48)
    status: Optional[Literal["cancelled"]] = None


class ContactMessageIn(BaseModel):
    """Website contact form submission (marketing site → admin inbox)."""

    name: str = Field(..., min_length=1, max_length=200)
    email: EmailStr
    subject: str = Field(..., min_length=1, max_length=500)
    message: str = Field(..., min_length=1, max_length=8000)


class PublicBookingIn(BaseModel):
    """Public marketing-site booking request (no auth). Creates `bookings` + finds/creates `customers` by email."""

    vehicle_id: str = Field(..., min_length=1, max_length=80)
    pickup_date: str = Field(..., min_length=8, max_length=40, description="YYYY-MM-DD")
    return_date: str = Field(..., min_length=8, max_length=40, description="YYYY-MM-DD")
    pickup_branch_id: Optional[str] = Field(None, max_length=80)
    return_branch_id: Optional[str] = Field(None, max_length=80)
    return_same: bool = True
    guest_full_name: str = Field(..., min_length=1, max_length=200)
    guest_email: EmailStr
    guest_phone: str = Field(..., min_length=5, max_length=48)
    notes: Optional[str] = Field(None, max_length=4000)


class SettingsIn(BaseModel):
    company_name: str = "NovaCar Admin"
    logo_url: Optional[str] = None
    currency: Literal["USD"] = "USD"
    timezone: str = "UTC"
    language: str = "en"
    deposit_rule: str = "20% of total"
    late_return_charge_per_hour: float = 10.0
    fuel_policy: str = "Return with full tank"
    smtp_host: Optional[str] = None
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_port: int = 465
    smtp_secure: bool = True
    payment_gateway: str = "Stripe"
    sms_provider: str = "Twilio"
    company_phone: Optional[str] = None
    company_email: Optional[str] = None
    company_description: Optional[str] = None
    website_url: Optional[str] = None
    address_line1: Optional[str] = None
    address_line2: Optional[str] = None
    city: Optional[str] = None
    state_region: Optional[str] = None
    postal_code: Optional[str] = None
    country: Optional[str] = None
    # Public marketing site (CanvasTours footer, etc.)
    footer_tagline: Optional[str] = None
    footer_description: Optional[str] = None
    footer_credit_line: Optional[str] = None
    business_hours_text: Optional[str] = None
    social_facebook_url: Optional[str] = None
    social_twitter_url: Optional[str] = None  # X (Twitter) profile or post URL
    social_instagram_url: Optional[str] = None
    social_linkedin_url: Optional[str] = None
    social_youtube_url: Optional[str] = None
    social_whatsapp_url: Optional[str] = None  # e.g. https://wa.me/15551234567
    social_tiktok_url: Optional[str] = None  # e.g. https://www.tiktok.com/@handle
    vehicle_categories: Optional[List[str]] = None
    vehicle_transmissions: Optional[List[str]] = None


DEFAULT_VEHICLE_CATEGORIES = [
    "SUV", "Sedan", "Luxury", "Van", "Pickup", "Economy", "Sports", "Truck",
]

DEFAULT_VEHICLE_TRANSMISSIONS = ["Automatic", "Manual", "Both"]


def _normalize_vehicle_option_list(options: Optional[List[Any]], defaults: List[str]) -> List[str]:
    if not options:
        return list(defaults)
    seen: set[str] = set()
    out: List[str] = []
    for raw in options:
        label = str(raw or "").strip()
        if not label:
            continue
        key = label.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(label)
    return out if out else list(defaults)


def _normalize_vehicle_category_list(categories: Optional[List[Any]]) -> List[str]:
    return _normalize_vehicle_option_list(categories, DEFAULT_VEHICLE_CATEGORIES)


def _normalize_vehicle_transmission_list(transmissions: Optional[List[Any]]) -> List[str]:
    return _normalize_vehicle_option_list(transmissions, DEFAULT_VEHICLE_TRANSMISSIONS)


async def _vehicle_option_master_list(settings_key: str, defaults: List[str]) -> List[str]:
    settings = await mysql_settings_get() or {}
    return _normalize_vehicle_option_list(settings.get(settings_key), defaults)


async def _vehicle_category_master_list() -> List[str]:
    return await _vehicle_option_master_list("vehicle_categories", DEFAULT_VEHICLE_CATEGORIES)


async def _vehicle_transmission_master_list() -> List[str]:
    return await _vehicle_option_master_list("vehicle_transmissions", DEFAULT_VEHICLE_TRANSMISSIONS)


async def _merged_vehicle_field_options(
    vehicle_field: str,
    settings_key: str,
    defaults: List[str],
) -> tuple[List[str], Dict[str, int]]:
    master = await _vehicle_option_master_list(settings_key, defaults)
    try:
        vehicles = await mysql_doc_list("vehicles", 5000)
    except Exception:
        logger.exception("vehicle %s options: list vehicles failed", vehicle_field)
        vehicles = []
    usage: Dict[str, int] = {}
    for v in vehicles:
        val = str(v.get(vehicle_field) or "").strip()
        if not val:
            continue
        usage[val] = usage.get(val, 0) + 1
    merged_seen: set[str] = set()
    merged: List[str] = []
    for label in master + sorted(usage.keys(), key=str.casefold):
        key = label.casefold()
        if key in merged_seen:
            continue
        merged_seen.add(key)
        merged.append(label)
    return merged, usage


async def _merged_vehicle_categories() -> tuple[List[str], Dict[str, int]]:
    return await _merged_vehicle_field_options("category", "vehicle_categories", DEFAULT_VEHICLE_CATEGORIES)


async def _merged_vehicle_transmissions() -> tuple[List[str], Dict[str, int]]:
    return await _merged_vehicle_field_options("transmission", "vehicle_transmissions", DEFAULT_VEHICLE_TRANSMISSIONS)


class VehicleCategoriesUpdateIn(BaseModel):
    categories: List[str] = Field(..., min_length=1, max_length=80)
    rename: Optional[Dict[str, str]] = Field(default=None)


class VehicleTransmissionsUpdateIn(BaseModel):
    transmissions: List[str] = Field(..., min_length=1, max_length=40)
    rename: Optional[Dict[str, str]] = Field(default=None)


async def _update_vehicle_field_options(
    *,
    vehicle_field: str,
    settings_key: str,
    defaults: List[str],
    options: List[str],
    rename: Optional[Dict[str, str]],
    activity: str,
    user_email: str,
) -> tuple[List[str], Dict[str, int]]:
    normalized = _normalize_vehicle_option_list(options, defaults)
    clean_rename: Dict[str, str] = {}
    for old, new in (rename or {}).items():
        old_l = str(old or "").strip()
        new_l = str(new or "").strip()
        if not old_l or not new_l or old_l.casefold() == new_l.casefold():
            continue
        clean_rename[old_l] = new_l
        if new_l.casefold() not in {c.casefold() for c in normalized}:
            normalized.append(new_l)
            normalized = _normalize_vehicle_option_list(normalized, defaults)

    if clean_rename:
        try:
            vehicles = await mysql_doc_list("vehicles", 5000)
        except Exception:
            logger.exception("%s: list vehicles failed", activity)
            raise HTTPException(status_code=503, detail="Could not load vehicles") from None
        for v in vehicles:
            current = str(v.get(vehicle_field) or "").strip()
            updated = clean_rename.get(current)
            if not updated:
                continue
            vid = str(v.get("id") or "").strip()
            if not vid:
                continue
            patch = {**v, vehicle_field: updated, "updated_at": now_iso()}
            await mysql_doc_update("vehicles", vid, patch)

    settings = await mysql_settings_get() or {}
    doc = {**_settings_default_dict(), **settings, settings_key: normalized, "updated_at": now_iso()}
    doc["id"] = "global"
    await mysql_settings_upsert(doc)
    await log_activity(user_email, activity)
    return await _merged_vehicle_field_options(vehicle_field, settings_key, defaults)

@api_router.post("/auth/login")
async def login(payload: LoginIn, response: Response):
    try:
        email = payload.email.lower()
        user = await mysql_user_find_by_email(email, exclude_password=False)
        if not user or not verify_password(payload.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid email or password")
        access = create_access_token(user["id"], email)
        refresh = create_refresh_token(user["id"])
        set_auth_cookies(response, access, refresh)
        try:
            await log_activity(user["email"], "login")
        except (PyMySQLOperationalError, PyMySQLInterfaceError):
            logger.warning("login: activity log skipped (mysql)")
        except Exception:
            logger.exception("login: activity log skipped")
        return {"user": UserOut(**user).model_dump(), "access_token": access, "refresh_token": refresh}
    except (PyMySQLOperationalError, PyMySQLInterfaceError):
        logger.exception("login failed: mysql not reachable (check MYSQL_HOST, MYSQL_USER, MYSQL_DATABASE on the server)")
        raise HTTPException(
            status_code=503,
            detail=(
                "Database unreachable from this API after reconnect attempts. "
                "Check MYSQL_* and DB_NAME on the server. On cPanel, if MYSQL_HOST was localhost, "
                "the API now connects via 127.0.0.1 (TCP); if you get Access denied, add a MySQL user "
                "allowed for 127.0.0.1 or set MYSQL_UNIX_SOCKET to your host’s MySQL socket path and "
                "MYSQL_USE_LOCALHOST_SOCKET=1. JWT misconfig returns 500, not 503."
            ),
        ) from None

@api_router.post("/auth/register")
async def register(payload: RegisterIn, response: Response):
    """Public sign-up for marketing / renter accounts (not elevated admin). Admins use seed + ADMIN_EMAIL."""
    email = payload.email.lower()
    if await mysql_user_find_by_email(email, exclude_password=False):
        raise HTTPException(status_code=400, detail="Email already registered")
    user_id = str(uuid.uuid4())
    role = (os.environ.get("PUBLIC_REGISTER_DEFAULT_ROLE") or "customer").strip() or "customer"
    phone = re.sub(r"\s+", " ", (payload.phone or "").strip())
    avatar_ref: Optional[str] = None
    if payload.avatar_data_url and str(payload.avatar_data_url).strip():
        try:
            raw_b, ct = _decode_registration_avatar_data_url(str(payload.avatar_data_url))
            avatar_ref = await _persist_registration_avatar(user_id, email, raw_b, ct)
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve)) from None
    doc = {
        "id": user_id,
        "email": email,
        "name": payload.name.strip(),
        "phone": phone or None,
        "avatar_url": avatar_ref,
        "password_hash": hash_password(payload.password),
        "role": role,
        "created_at": now_iso(),
    }
    await mysql_user_insert(doc)
    access = create_access_token(user_id, email)
    refresh = create_refresh_token(user_id)
    set_auth_cookies(response, access, refresh)
    fresh = await mysql_user_find_by_id(user_id, exclude_password=True)
    if not fresh:
        raise HTTPException(status_code=500, detail="Registration incomplete")
    return {
        "user": UserOut(**fresh).model_dump(),
        "access_token": access,
        "refresh_token": refresh,
    }

@api_router.post("/auth/logout")
async def logout(response: Response):
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path="/")
    return {"ok": True}


@api_router.post("/auth/forgot-password")
async def forgot_password(payload: ForgotPasswordIn):
    """Request a password reset link by email (always returns generic success)."""
    email = payload.email.lower().strip()
    generic = {
        "ok": True,
        "message": "If an account exists for that email, we sent password reset instructions.",
    }
    try:
        user = await mysql_user_find_by_email(email, exclude_password=False)
    except Exception:
        logger.exception("forgot_password: lookup failed")
        return generic
    if not user:
        return generic

    token = create_password_reset_token(str(user["id"]), email)
    base_url = await _password_reset_frontend_url()
    reset_link = f"{base_url}/reset-password?token={quote(token)}"
    settings = await _effective_settings_doc()
    company = str(settings.get("company_name") or "Car Rental").strip()
    guest_name = str(user.get("name") or email.split("@")[0]).strip()
    subject = f"{company} — reset your password"
    plain_body, html_body = _build_password_reset_email(
        guest_name=guest_name,
        company=company,
        reset_link=reset_link,
        company_email=str(settings.get("company_email") or "").strip(),
    )
    sent = await _send_marketing_email(email, subject, plain_body, html_body)
    if not sent:
        logger.warning("forgot_password: email not sent for %s (check SMTP)", email)
    else:
        try:
            await log_activity(email, "password_reset_requested")
        except Exception:
            pass
    return generic


@api_router.get("/auth/reset-password/validate")
async def validate_reset_password_token(token: str = Query(..., min_length=10, max_length=4096)):
    """Check whether a reset token is still valid before showing the reset form."""
    try:
        data = decode_password_reset_token(token.strip())
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=400, detail="Reset link expired. Request a new one.") from None
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=400, detail="Invalid reset link.") from None
    user = await mysql_user_find_by_id(str(data.get("sub") or ""), exclude_password=True)
    if not user:
        raise HTTPException(status_code=400, detail="Invalid reset link.")
    em = str(data.get("email") or user.get("email") or "")
    return {"ok": True, "email": em}


@api_router.post("/auth/reset-password")
async def reset_password(payload: ResetPasswordIn):
    """Set a new password using a valid reset token."""
    try:
        data = decode_password_reset_token(payload.token.strip())
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=400, detail="Reset link expired. Request a new one.") from None
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=400, detail="Invalid reset link.") from None

    uid = str(data.get("sub") or "")
    token_email = str(data.get("email") or "").lower()
    user = await mysql_user_find_by_id(uid, exclude_password=False)
    if not user or str(user.get("email") or "").lower() != token_email:
        raise HTTPException(status_code=400, detail="Invalid reset link.")

    await mysql_user_update_password(token_email, hash_password(payload.password))
    try:
        await log_activity(token_email, "password_reset_completed")
    except Exception:
        pass
    return {"ok": True, "message": "Password updated. You can sign in with your new password."}

@api_router.get("/auth/me")
async def me(user=Depends(get_current_user)):
    return user


@api_router.patch("/auth/me")
async def patch_me(payload: MeProfilePatchIn, user=Depends(get_current_user)):
    """Update name, phone, and/or avatar for the current user."""
    uid = str(user.get("id") or "")
    if not uid:
        raise HTTPException(status_code=401, detail="Not authenticated")
    email = str(user.get("email") or "")
    body = payload.model_dump(exclude_unset=True)
    patch_db: Dict[str, Any] = {}

    if "name" in body:
        n = str(body.get("name") or "").strip()
        if not n:
            raise HTTPException(status_code=400, detail="Name cannot be empty")
        patch_db["name"] = n

    if "phone" in body:
        p = re.sub(r"\s+", " ", str(body.get("phone") or "").strip())
        patch_db["phone"] = p or None

    if "avatar_data_url" in body and str(body.get("avatar_data_url") or "").strip():
        try:
            raw_b, ct = _decode_registration_avatar_data_url(
                str(body["avatar_data_url"]).strip()
            )
            patch_db["avatar_url"] = await _persist_registration_avatar(
                uid, email, raw_b, ct
            )
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve)) from None

    if patch_db:
        await mysql_user_apply_patch(uid, patch_db)

    fresh = await mysql_user_find_by_id(uid, exclude_password=True)
    if not fresh:
        raise HTTPException(status_code=500, detail="Profile update incomplete")
    return UserOut(**fresh).model_dump()


@api_router.get("/me/bookings")
async def list_my_bookings(user=Depends(get_current_user), limit: int = Query(50, ge=1, le=200)):
    """Vehicle + destination bookings for the logged-in user (by customer link or guest email)."""
    email = str(user.get("email") or "").strip().lower()
    if not email:
        return []
    cids = await _my_booking_customer_ids(email)
    try:
        vehicle_rows = await mysql_doc_list("bookings", 2000)
        destination_rows = await mysql_doc_list("destination_bookings", 2000)
        vehicles = await mysql_doc_list("vehicles", 2000)
    except Exception:
        logger.exception("list_my_bookings: list failed")
        return []
    vmap = {str(v.get("id")): v for v in vehicles if v.get("id")}
    out: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for b in vehicle_rows:
        bid = str(b.get("id") or "")
        if not bid or bid in seen or not _booking_owned_by_user(b, cids, email):
            continue
        seen.add(bid)
        out.append(_serialize_my_vehicle_booking(b, vmap))
    for b in destination_rows:
        bid = str(b.get("id") or "")
        if not bid or bid in seen or not _booking_owned_by_user(b, cids, email):
            continue
        seen.add(bid)
        out.append(_serialize_my_destination_booking(b))

    def sort_key(row: Dict[str, Any]) -> str:
        if row.get("kind") == "destination":
            return str(row.get("travel_date") or row.get("created_at") or "")
        return str(row.get("pickup_date") or row.get("created_at") or "")

    out.sort(key=sort_key, reverse=True)
    return out[:limit]


@api_router.get("/me/bookings/{item_id}")
async def get_my_booking(item_id: str, user=Depends(get_current_user)):
    """Single vehicle or destination booking owned by the current user."""
    email = str(user.get("email") or "").strip().lower()
    cids = await _my_booking_customer_ids(email)
    needle = str(item_id or "").strip()
    if not needle:
        raise HTTPException(status_code=404, detail="Booking not found")
    b = await mysql_doc_find_one("bookings", needle)
    if b and _booking_owned_by_user(b, cids, email):
        vehicles = await mysql_doc_list("vehicles", 2000)
        vmap = {str(v.get("id")): v for v in vehicles if v.get("id")}
        return _serialize_my_vehicle_booking(b, vmap)
    db = await mysql_doc_find_one("destination_bookings", needle)
    if db and _booking_owned_by_user(db, cids, email):
        return _serialize_my_destination_booking(db)
    raise HTTPException(status_code=404, detail="Booking not found")


@api_router.patch("/me/bookings/{item_id}")
async def patch_my_vehicle_booking(
    item_id: str,
    payload: MyVehicleBookingUpdateIn,
    user=Depends(get_current_user),
):
    """Update or cancel the user's pending vehicle rental booking."""
    email = str(user.get("email") or "").strip().lower()
    cids = await _my_booking_customer_ids(email)
    existing = await mysql_doc_find_one("bookings", item_id)
    if not existing or not _booking_owned_by_user(existing, cids, email):
        raise HTTPException(status_code=404, detail="Booking not found")
    return await _apply_my_vehicle_booking_update(existing, payload)


@api_router.patch("/me/destination-bookings/{item_id}")
async def patch_my_destination_booking(
    item_id: str,
    payload: MyDestinationBookingUpdateIn,
    user=Depends(get_current_user),
):
    """Update or cancel the user's pending destination package booking."""
    email = str(user.get("email") or "").strip().lower()
    cids = await _my_booking_customer_ids(email)
    existing = await mysql_doc_find_one("destination_bookings", item_id)
    if not existing or not _booking_owned_by_user(existing, cids, email):
        raise HTTPException(status_code=404, detail="Booking not found")
    return await _apply_my_destination_booking_update(existing, payload)


@api_router.post("/auth/refresh")
async def refresh_token(request: Request, response: Response):
    rt = request.cookies.get("refresh_token")
    if not rt:
        raise HTTPException(status_code=401, detail="No refresh token")
    try:
        payload = jwt.decode(rt, get_jwt_secret(), algorithms=[JWT_ALGORITHM])
        if payload.get("type") != "refresh":
            raise HTTPException(status_code=401, detail="Invalid token type")
        user = await mysql_user_find_by_id(payload["sub"], exclude_password=False)
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        new_access = create_access_token(user["id"], user["email"])
        response.set_cookie("access_token", new_access, httponly=True, secure=False, samesite="lax", max_age=43200, path="/")
        return {"ok": True}
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid refresh token")

BOOKING_STATUS_VALUES = ("pending", "confirmed", "ongoing", "completed", "cancelled")


def _booking_status_label(status: str) -> str:
    s = (status or "pending").strip().lower()
    return s.replace("_", " ").capitalize()


def _booking_status_color(status: str) -> str:
    return {
        "pending": "#D97706",
        "confirmed": "#2563EB",
        "ongoing": "#7C3AED",
        "completed": "#059669",
        "cancelled": "#DC2626",
    }.get((status or "").strip().lower(), "#E60000")


MY_BOOKING_EDITABLE_STATUSES = frozenset({"pending"})
MY_BOOKING_CANCELLABLE_STATUSES = frozenset({"pending", "confirmed"})


async def _my_booking_customer_ids(email: str) -> Set[str]:
    em = str(email or "").strip().lower()
    if not em:
        return set()
    try:
        customers = await mysql_doc_list("customers", 2000)
    except Exception:
        logger.exception("_my_booking_customer_ids: list customers failed")
        return set()
    return {
        str(c.get("id"))
        for c in customers
        if str(c.get("email") or "").strip().lower() == em and c.get("id")
    }


def _booking_owned_by_user(booking: Dict[str, Any], cids: Set[str], email: str) -> bool:
    em = str(email or "").strip().lower()
    if not em:
        return False
    cid = str(booking.get("customer_id") or "")
    guest = str(booking.get("guest_email_snapshot") or "").strip().lower()
    return (cid and cid in cids) or guest == em


def _my_booking_editable(status: Any) -> bool:
    return str(status or "pending").strip().lower() in MY_BOOKING_EDITABLE_STATUSES


def _serialize_my_vehicle_booking(b: Dict[str, Any], vmap: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    vid = str(b.get("vehicle_id") or "")
    v = vmap.get(vid)
    status = str(b.get("status") or "pending")
    pid = b.get("pickup_branch_id")
    rid = b.get("return_branch_id")
    return {
        "kind": "vehicle",
        "id": b.get("id"),
        "status": status,
        "payment_status": b.get("payment_status"),
        "total_amount": b.get("total_amount"),
        "notes": b.get("notes") or "",
        "guest_name": b.get("guest_name_snapshot"),
        "guest_email": b.get("guest_email_snapshot"),
        "guest_phone": b.get("guest_phone_snapshot"),
        "created_at": b.get("created_at"),
        "updated_at": b.get("updated_at"),
        "editable": _my_booking_editable(status),
        "pickup_date": b.get("pickup_date"),
        "return_date": b.get("return_date"),
        "pickup_location": b.get("pickup_location"),
        "return_location": b.get("return_location"),
        "pickup_branch_id": pid,
        "return_branch_id": rid,
        "return_same": bool(pid and rid and str(pid) == str(rid)),
        "rental_days": b.get("rental_days"),
        "daily_rate": b.get("daily_rate_snapshot"),
        "vehicle_id": b.get("vehicle_id"),
        "vehicle_name": ((v.get("name") if v else None) or b.get("vehicle_name_snapshot")),
        "vehicle_brand": (v.get("brand") if v else None),
        "vehicle_model": (v.get("model_name") if v else None),
        "vehicle_category": (v.get("category") if v else None),
    }


def _serialize_my_destination_booking(b: Dict[str, Any]) -> Dict[str, Any]:
    status = str(b.get("status") or "pending")
    return {
        "kind": "destination",
        "id": b.get("id"),
        "status": status,
        "payment_status": b.get("payment_status"),
        "total_amount": b.get("total_amount"),
        "notes": b.get("notes") or "",
        "guest_name": b.get("guest_name_snapshot"),
        "guest_email": b.get("guest_email_snapshot"),
        "guest_phone": b.get("guest_phone_snapshot"),
        "created_at": b.get("created_at"),
        "updated_at": b.get("updated_at"),
        "editable": _my_booking_editable(status),
        "destination_id": b.get("destination_id"),
        "destination_title": b.get("destination_title_snapshot"),
        "destination_slug": b.get("destination_slug_snapshot"),
        "travel_date": b.get("travel_date"),
        "party_size": b.get("party_size"),
        "price_snapshot": b.get("price_snapshot"),
        "price_currency": b.get("price_currency_snapshot") or "USD",
        "price_suffix": b.get("price_suffix_snapshot") or "/person",
    }


async def _apply_my_vehicle_booking_update(
    existing: Dict[str, Any],
    payload: MyVehicleBookingUpdateIn,
) -> Dict[str, Any]:
    status = str(existing.get("status") or "pending").strip().lower()
    patch = payload.model_dump(exclude_unset=True)

    if patch.get("status") == "cancelled":
        if status not in MY_BOOKING_CANCELLABLE_STATUSES:
            raise HTTPException(status_code=400, detail="This booking can no longer be cancelled online.")
        doc = {**existing, "status": "cancelled", "updated_at": now_iso()}
        await mysql_doc_update("bookings", str(existing["id"]), doc)
        vehicles = await mysql_doc_list("vehicles", 2000)
        vmap = {str(v.get("id")): v for v in vehicles if v.get("id")}
        updated = await mysql_doc_find_one("bookings", str(existing["id"]))
        return _serialize_my_vehicle_booking(updated or doc, vmap)

    if not _my_booking_editable(status):
        raise HTTPException(status_code=400, detail="Only pending bookings can be modified.")

    doc = {**existing}
    if "pickup_date" in patch or "return_date" in patch:
        try:
            d_pick = _parse_public_booking_calendar_date(
                patch.get("pickup_date") or str(existing.get("pickup_date") or "")
            )
            d_ret = _parse_public_booking_calendar_date(
                patch.get("return_date") or str(existing.get("return_date") or "")
            )
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid pickup_date or return_date (use YYYY-MM-DD).") from None
        if d_ret < d_pick:
            raise HTTPException(status_code=400, detail="Return date must be on or after pickup date.")
        rental_days = max(1, (d_ret - d_pick).days + 1)
        doc["pickup_date"] = d_pick.isoformat()
        doc["return_date"] = d_ret.isoformat()
        doc["rental_days"] = rental_days
        vid = str(existing.get("vehicle_id") or "")
        v = await mysql_doc_find_one("vehicles", vid) if vid else None
        daily = float(
            (v.get("daily_rate") if v else None) or existing.get("daily_rate_snapshot") or 0
        )
        if daily <= 0:
            raise HTTPException(status_code=400, detail="Cannot recalculate total for this vehicle.")
        doc["daily_rate_snapshot"] = daily
        doc["total_amount"] = round(daily * float(rental_days), 2)

    if any(k in patch for k in ("pickup_branch_id", "return_branch_id", "return_same")):
        return_same = patch.get("return_same")
        if return_same is None:
            pid = str(doc.get("pickup_branch_id") or patch.get("pickup_branch_id") or "").strip() or None
            rid = str(doc.get("return_branch_id") or patch.get("return_branch_id") or "").strip() or None
            return_same = bool(pid and rid and pid == rid)
        else:
            return_same = bool(return_same)
        pid = str(patch.get("pickup_branch_id") or doc.get("pickup_branch_id") or "").strip() or None
        rid = str(patch.get("return_branch_id") or doc.get("return_branch_id") or "").strip() or None
        if return_same and pid:
            rid = pid
        if "pickup_branch_id" in patch:
            doc["pickup_branch_id"] = pid
        if "return_branch_id" in patch or return_same:
            doc["return_branch_id"] = rid
        try:
            br_list = await mysql_doc_list("branches", 500)
        except Exception:
            br_list = []
        bmap = _branch_display_map(br_list)
        if pid:
            doc["pickup_location"] = bmap.get(pid, doc.get("pickup_location") or f"Branch {pid}")
        if rid:
            doc["return_location"] = bmap.get(rid, doc.get("return_location") or f"Branch {rid}")

    if "notes" in patch:
        doc["notes"] = (patch.get("notes") or "").strip()
    if patch.get("guest_full_name"):
        doc["guest_name_snapshot"] = str(patch["guest_full_name"]).strip()
    if patch.get("guest_phone"):
        doc["guest_phone_snapshot"] = str(patch["guest_phone"]).strip()

    doc["updated_at"] = now_iso()
    await mysql_doc_update("bookings", str(existing["id"]), doc)
    vehicles = await mysql_doc_list("vehicles", 2000)
    vmap = {str(v.get("id")): v for v in vehicles if v.get("id")}
    updated = await mysql_doc_find_one("bookings", str(existing["id"]))
    return _serialize_my_vehicle_booking(updated or doc, vmap)


async def _apply_my_destination_booking_update(
    existing: Dict[str, Any],
    payload: MyDestinationBookingUpdateIn,
) -> Dict[str, Any]:
    status = str(existing.get("status") or "pending").strip().lower()
    patch = payload.model_dump(exclude_unset=True)

    if patch.get("status") == "cancelled":
        if status not in MY_BOOKING_CANCELLABLE_STATUSES:
            raise HTTPException(status_code=400, detail="This booking can no longer be cancelled online.")
        doc = {**existing, "status": "cancelled", "updated_at": now_iso()}
        await mysql_doc_update("destination_bookings", str(existing["id"]), doc)
        updated = await mysql_doc_find_one("destination_bookings", str(existing["id"]))
        result = updated or doc
        await _notify_destination_booking_status_change(
            result, old_status=status, new_status="cancelled"
        )
        return _serialize_my_destination_booking(result)

    if not _my_booking_editable(status):
        raise HTTPException(status_code=400, detail="Only pending bookings can be modified.")

    doc = {**existing}
    price = float(existing.get("price_snapshot") or 0)
    if price <= 0:
        dest = await _find_marketing_destination_by_ref(str(existing.get("destination_id") or ""))
        if dest:
            try:
                price = float(dest.get("price_amount") or 0)
            except (TypeError, ValueError):
                price = 0.0
            if price > 0:
                doc["price_snapshot"] = price

    if "travel_date" in patch:
        try:
            travel = _parse_public_booking_calendar_date(str(patch["travel_date"]))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid travel_date (use YYYY-MM-DD).") from None
        doc["travel_date"] = travel.isoformat()

    if "party_size" in patch:
        doc["party_size"] = int(patch["party_size"])

    party = int(doc.get("party_size") or 1)
    unit = float(doc.get("price_snapshot") or 0)
    if unit > 0:
        doc["total_amount"] = round(unit * float(party), 2)

    if "notes" in patch:
        doc["notes"] = (patch.get("notes") or "").strip()
    if patch.get("guest_full_name"):
        doc["guest_name_snapshot"] = str(patch["guest_full_name"]).strip()
    if patch.get("guest_phone"):
        doc["guest_phone_snapshot"] = str(patch["guest_phone"]).strip()

    doc["updated_at"] = now_iso()
    await mysql_doc_update("destination_bookings", str(existing["id"]), doc)
    updated = await mysql_doc_find_one("destination_bookings", str(existing["id"]))
    return _serialize_my_destination_booking(updated or doc)


def _esc(value: Any) -> str:
    return html_lib.escape(str(value or ""), quote=True)


def _build_booking_status_email(
    *,
    guest_name: str,
    company: str,
    booking_ref: str,
    vehicle: str,
    pickup: str,
    return_date: str,
    old_status: str,
    new_status: str,
    company_phone: str = "",
    company_email: str = "",
) -> Tuple[str, str]:
    """Plain-text + HTML bodies for booking status notification."""
    ref_line = f" ({booking_ref.upper()})" if booking_ref else ""
    old_l = _booking_status_label(old_status)
    new_l = _booking_status_label(new_status)
    new_color = _booking_status_color(new_status)

    plain = (
        f"Hello {guest_name},\n\n"
        f"Your rental booking{ref_line} status has been updated.\n\n"
        f"Vehicle: {vehicle}\n"
        f"Pickup: {pickup or '—'}\n"
        f"Return: {return_date or '—'}\n"
        f"Previous status: {old_l}\n"
        f"New status: {new_l}\n\n"
        f"If you have questions, reply to this email or contact {company}.\n\n"
        f"— {company}\n"
    )

    contact_bits = []
    if company_email:
        contact_bits.append(f'<a href="mailto:{_esc(company_email)}" style="color:#E60000;text-decoration:none;">{_esc(company_email)}</a>')
    if company_phone:
        contact_bits.append(f'<span style="color:#525252;">{_esc(company_phone)}</span>')
    contact_html = " · ".join(contact_bits) if contact_bits else ""

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{_esc(company)} booking update</title>
</head>
<body style="margin:0;padding:0;background-color:#f4f4f5;font-family:Arial,Helvetica,sans-serif;color:#171717;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:#f4f4f5;padding:32px 16px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width:600px;background:#ffffff;border:1px solid #e5e5e5;border-radius:8px;overflow:hidden;">
          <tr>
            <td style="background:#0a0a0a;padding:28px 32px;border-bottom:4px solid #E60000;">
              <div style="font-size:11px;letter-spacing:0.2em;text-transform:uppercase;color:#a3a3a3;margin-bottom:8px;">Reservation update</div>
              <div style="font-size:24px;font-weight:700;color:#ffffff;line-height:1.2;">{_esc(company)}</div>
            </td>
          </tr>
          <tr>
            <td style="padding:32px;">
              <p style="margin:0 0 16px;font-size:16px;line-height:1.6;color:#171717;">Hello <strong>{_esc(guest_name)}</strong>,</p>
              <p style="margin:0 0 24px;font-size:15px;line-height:1.6;color:#525252;">
                Your rental booking{ref_line} status has been updated. Here are the latest details:
              </p>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin-bottom:24px;background:#fafafa;border:1px solid #e5e5e5;border-radius:8px;">
                <tr>
                  <td style="padding:20px 24px;">
                    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">
                      <tr>
                        <td style="padding:8px 0;font-size:11px;text-transform:uppercase;letter-spacing:0.12em;color:#737373;width:38%;">Booking ref</td>
                        <td style="padding:8px 0;font-size:14px;font-weight:600;color:#171717;font-family:Consolas,Monaco,monospace;">{_esc(booking_ref.upper() if booking_ref else "—")}</td>
                      </tr>
                      <tr>
                        <td style="padding:8px 0;font-size:11px;text-transform:uppercase;letter-spacing:0.12em;color:#737373;">Vehicle</td>
                        <td style="padding:8px 0;font-size:14px;font-weight:600;color:#171717;">{_esc(vehicle)}</td>
                      </tr>
                      <tr>
                        <td style="padding:8px 0;font-size:11px;text-transform:uppercase;letter-spacing:0.12em;color:#737373;">Pickup</td>
                        <td style="padding:8px 0;font-size:14px;color:#171717;">{_esc(pickup or "—")}</td>
                      </tr>
                      <tr>
                        <td style="padding:8px 0;font-size:11px;text-transform:uppercase;letter-spacing:0.12em;color:#737373;">Return</td>
                        <td style="padding:8px 0;font-size:14px;color:#171717;">{_esc(return_date or "—")}</td>
                      </tr>
                    </table>
                  </td>
                </tr>
              </table>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin-bottom:28px;">
                <tr>
                  <td width="48%" style="padding:16px;background:#f5f5f5;border:1px solid #e5e5e5;border-radius:8px;vertical-align:top;">
                    <div style="font-size:10px;text-transform:uppercase;letter-spacing:0.14em;color:#737373;margin-bottom:8px;">Previous</div>
                    <div style="font-size:15px;font-weight:700;color:#525252;text-transform:capitalize;">{_esc(old_l)}</div>
                  </td>
                  <td width="4%"></td>
                  <td width="48%" style="padding:16px;background:#fff5f5;border:1px solid #fecaca;border-radius:8px;vertical-align:top;">
                    <div style="font-size:10px;text-transform:uppercase;letter-spacing:0.14em;color:#737373;margin-bottom:8px;">New status</div>
                    <div style="display:inline-block;padding:6px 12px;border-radius:999px;background:{new_color};color:#ffffff;font-size:13px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;">{_esc(new_l)}</div>
                  </td>
                </tr>
              </table>
              <p style="margin:0 0 8px;font-size:14px;line-height:1.6;color:#525252;">
                If you have any questions, reply to this email and our team will assist you.
              </p>
              {f'<p style="margin:0;font-size:13px;line-height:1.6;">{contact_html}</p>' if contact_html else ''}
            </td>
          </tr>
          <tr>
            <td style="padding:20px 32px;background:#fafafa;border-top:1px solid #e5e5e5;">
              <p style="margin:0;font-size:12px;line-height:1.5;color:#737373;text-align:center;">
                © {_esc(company)} · Automated booking notification
              </p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""
    return plain, html


def _build_destination_booking_status_email(
    *,
    guest_name: str,
    company: str,
    booking_ref: str,
    package_title: str,
    travel_date: str,
    party_size: int,
    total_amount: Any,
    price_currency: str,
    old_status: str,
    new_status: str,
    company_phone: str = "",
    company_email: str = "",
) -> Tuple[str, str]:
    """Plain-text + HTML bodies for destination package booking status notification."""
    ref_line = f" ({booking_ref.upper()})" if booking_ref else ""
    old_l = _booking_status_label(old_status)
    new_l = _booking_status_label(new_status)
    new_color = _booking_status_color(new_status)
    pkg = (package_title or "your destination package").strip()
    travel = (travel_date or "")[:10] or "—"
    party = max(1, int(party_size or 1))
    try:
        amount = float(total_amount or 0)
    except (TypeError, ValueError):
        amount = 0.0
    cur = (price_currency or "USD").strip().upper()
    amount_line = f"{cur} {amount:,.2f}" if amount > 0 else "—"

    plain = (
        f"Hello {guest_name},\n\n"
        f"Your destination package booking{ref_line} status has been updated.\n\n"
        f"Package: {pkg}\n"
        f"Travel date: {travel}\n"
        f"Party size: {party}\n"
        f"Total: {amount_line}\n"
        f"Previous status: {old_l}\n"
        f"New status: {new_l}\n\n"
        f"If you have questions, reply to this email or contact {company}.\n\n"
        f"— {company}\n"
    )

    contact_bits = []
    if company_email:
        contact_bits.append(f'<a href="mailto:{_esc(company_email)}" style="color:#E60000;text-decoration:none;">{_esc(company_email)}</a>')
    if company_phone:
        contact_bits.append(f'<span style="color:#525252;">{_esc(company_phone)}</span>')
    contact_html = " · ".join(contact_bits) if contact_bits else ""

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{_esc(company)} package booking update</title>
</head>
<body style="margin:0;padding:0;background-color:#f4f4f5;font-family:Arial,Helvetica,sans-serif;color:#171717;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:#f4f4f5;padding:32px 16px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width:600px;background:#ffffff;border:1px solid #e5e5e5;border-radius:8px;overflow:hidden;">
          <tr>
            <td style="background:#0a0a0a;padding:28px 32px;border-bottom:4px solid #E60000;">
              <div style="font-size:11px;letter-spacing:0.2em;text-transform:uppercase;color:#a3a3a3;margin-bottom:8px;">Package booking update</div>
              <div style="font-size:24px;font-weight:700;color:#ffffff;line-height:1.2;">{_esc(company)}</div>
            </td>
          </tr>
          <tr>
            <td style="padding:32px;">
              <p style="margin:0 0 16px;font-size:16px;line-height:1.6;color:#171717;">Hello <strong>{_esc(guest_name)}</strong>,</p>
              <p style="margin:0 0 24px;font-size:15px;line-height:1.6;color:#525252;">
                Your Rwanda destination package booking{ref_line} status has been updated. Here are the latest details:
              </p>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin-bottom:24px;background:#fafafa;border:1px solid #e5e5e5;border-radius:8px;">
                <tr>
                  <td style="padding:20px 24px;">
                    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">
                      <tr>
                        <td style="padding:8px 0;font-size:11px;text-transform:uppercase;letter-spacing:0.12em;color:#737373;width:38%;">Booking ref</td>
                        <td style="padding:8px 0;font-size:14px;font-weight:600;color:#171717;font-family:Consolas,Monaco,monospace;">{_esc(booking_ref.upper() if booking_ref else "—")}</td>
                      </tr>
                      <tr>
                        <td style="padding:8px 0;font-size:11px;text-transform:uppercase;letter-spacing:0.12em;color:#737373;">Package</td>
                        <td style="padding:8px 0;font-size:14px;font-weight:600;color:#171717;">{_esc(pkg)}</td>
                      </tr>
                      <tr>
                        <td style="padding:8px 0;font-size:11px;text-transform:uppercase;letter-spacing:0.12em;color:#737373;">Travel date</td>
                        <td style="padding:8px 0;font-size:14px;color:#171717;">{_esc(travel)}</td>
                      </tr>
                      <tr>
                        <td style="padding:8px 0;font-size:11px;text-transform:uppercase;letter-spacing:0.12em;color:#737373;">Party size</td>
                        <td style="padding:8px 0;font-size:14px;color:#171717;">{_esc(str(party))}</td>
                      </tr>
                      <tr>
                        <td style="padding:8px 0;font-size:11px;text-transform:uppercase;letter-spacing:0.12em;color:#737373;">Total</td>
                        <td style="padding:8px 0;font-size:14px;color:#171717;">{_esc(amount_line)}</td>
                      </tr>
                    </table>
                  </td>
                </tr>
              </table>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin-bottom:28px;">
                <tr>
                  <td width="48%" style="padding:16px;background:#f5f5f5;border:1px solid #e5e5e5;border-radius:8px;vertical-align:top;">
                    <div style="font-size:10px;text-transform:uppercase;letter-spacing:0.14em;color:#737373;margin-bottom:8px;">Previous</div>
                    <div style="font-size:15px;font-weight:700;color:#525252;text-transform:capitalize;">{_esc(old_l)}</div>
                  </td>
                  <td width="4%"></td>
                  <td width="48%" style="padding:16px;background:#fff5f5;border:1px solid #fecaca;border-radius:8px;vertical-align:top;">
                    <div style="font-size:10px;text-transform:uppercase;letter-spacing:0.14em;color:#737373;margin-bottom:8px;">New status</div>
                    <div style="display:inline-block;padding:6px 12px;border-radius:999px;background:{new_color};color:#ffffff;font-size:13px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;">{_esc(new_l)}</div>
                  </td>
                </tr>
              </table>
              <p style="margin:0 0 8px;font-size:14px;line-height:1.6;color:#525252;">
                If you have any questions, reply to this email and our team will assist you.
              </p>
              {f'<p style="margin:0;font-size:13px;line-height:1.6;">{contact_html}</p>' if contact_html else ''}
            </td>
          </tr>
          <tr>
            <td style="padding:20px 32px;background:#fafafa;border-top:1px solid #e5e5e5;">
              <p style="margin:0;font-size:12px;line-height:1.5;color:#737373;text-align:center;">
                © {_esc(company)} · Automated package booking notification
              </p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""
    return plain, html


async def _password_reset_frontend_url() -> str:
    for key in ("PUBLIC_APP_URL", "MARKETING_SITE_URL", "FRONTEND_URL"):
        raw = os.environ.get(key)
        if raw and str(raw).strip() and str(raw).strip() != "*":
            return str(raw).strip().rstrip("/")
    settings = await _effective_settings_doc()
    site = str(settings.get("website_url") or "").strip().rstrip("/")
    if site:
        if not site.lower().startswith(("http://", "https://")):
            site = f"https://{site}"
        return site.rstrip("/")
    return "http://localhost:5173"


def _build_password_reset_email(
    *,
    guest_name: str,
    company: str,
    reset_link: str,
    company_email: str = "",
) -> Tuple[str, str]:
    plain = (
        f"Hello {guest_name},\n\n"
        f"We received a request to reset your {company} account password.\n\n"
        f"Open this link to choose a new password (valid for 1 hour):\n{reset_link}\n\n"
        f"If you did not request this, you can ignore this email.\n\n"
        f"— {company}\n"
    )
    contact = (
        f'<p style="margin:16px 0 0;font-size:13px;color:#737373;">Questions? '
        f'<a href="mailto:{_esc(company_email)}" style="color:#E60000;text-decoration:none;">{_esc(company_email)}</a></p>'
        if company_email
        else ""
    )
    html = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/></head>
<body style="margin:0;padding:0;background:#f4f4f5;font-family:Arial,Helvetica,sans-serif;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="padding:32px 16px;background:#f4f4f5;">
    <tr><td align="center">
      <table role="presentation" width="100%" style="max-width:600px;background:#fff;border:1px solid #e5e5e5;border-radius:8px;overflow:hidden;">
        <tr><td style="background:#0a0a0a;padding:28px 32px;border-bottom:4px solid #E60000;">
          <div style="font-size:11px;letter-spacing:0.2em;text-transform:uppercase;color:#a3a3a3;margin-bottom:8px;">Password reset</div>
          <div style="font-size:24px;font-weight:700;color:#fff;">{_esc(company)}</div>
        </td></tr>
        <tr><td style="padding:32px;">
          <p style="margin:0 0 16px;font-size:16px;line-height:1.6;color:#171717;">Hello <strong>{_esc(guest_name)}</strong>,</p>
          <p style="margin:0 0 24px;font-size:15px;line-height:1.6;color:#525252;">
            Tap the button below to set a new password. This link expires in <strong>1 hour</strong>.
          </p>
          <table role="presentation" cellspacing="0" cellpadding="0" style="margin:0 0 24px;">
            <tr><td style="border-radius:6px;background:#E60000;">
              <a href="{_esc(reset_link)}" style="display:inline-block;padding:14px 28px;font-size:14px;font-weight:700;color:#fff;text-decoration:none;text-transform:uppercase;letter-spacing:0.08em;">Reset password</a>
            </td></tr>
          </table>
          <p style="margin:0 0 8px;font-size:12px;line-height:1.5;color:#737373;word-break:break-all;">Or copy this link:<br/>{_esc(reset_link)}</p>
          <p style="margin:0;font-size:13px;line-height:1.6;color:#737373;">If you did not request a reset, ignore this email — your password will stay the same.</p>
          {contact}
        </td></tr>
        <tr><td style="padding:20px 32px;background:#fafafa;border-top:1px solid #e5e5e5;text-align:center;">
          <p style="margin:0;font-size:12px;color:#737373;">© {_esc(company)}</p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body></html>"""
    return plain, html


async def _send_marketing_email(
    to_email: str,
    subject: str,
    plain_body: str,
    html_body: Optional[str] = None,
) -> bool:
    settings = await _effective_settings_doc()
    smtp = _resolve_smtp_config(settings)
    if not smtp["host"]:
        logger.warning("email skipped: SMTP host not configured")
        return False
    try:
        import asyncio

        await asyncio.to_thread(
            _send_smtp_email_sync,
            smtp["host"],
            smtp["port"],
            smtp["user"],
            smtp["password"],
            smtp["from_addr"],
            to_email,
            subject,
            plain_body,
            html_body=html_body,
            use_ssl=smtp["use_ssl"],
        )
        return True
    except Exception:
        logger.exception("email failed for %s", to_email)
        return False


def _format_fleet_rate(amount: Any, currency: str) -> str:
    try:
        n = float(amount)
    except (TypeError, ValueError):
        return "—"
    if currency == "RWF":
        return f"RWF {n:,.0f}"
    return f"${n:,.2f}"


def _build_new_vehicle_alert_email(
    *,
    subscriber_name: str,
    company: str,
    vehicle: Dict[str, Any],
    fleet_url: str,
    unsubscribe_url: str,
    currency: str,
    headline: str = "New vehicle on our fleet",
) -> Tuple[str, str]:
    vname = str(vehicle.get("name") or "").strip() or "New vehicle"
    brand = str(vehicle.get("brand") or "").strip()
    model = str(vehicle.get("model_name") or "").strip()
    category = str(vehicle.get("category") or "").strip()
    rate = _format_fleet_rate(vehicle.get("daily_rate"), currency)
    seats = vehicle.get("seats")
    transmission = str(vehicle.get("transmission") or "").strip()
    fuel = str(vehicle.get("fuel_type") or "").strip()
    detail_url = f"{fleet_url.rstrip('/')}/car-details/{vehicle.get('id')}"
    brand_model = f"{brand} {model}".strip()

    plain_lines = [
        f"Hello {subscriber_name or 'there'},",
        "",
        f"{headline} at {company}!",
        "",
        vname,
    ]
    if brand_model:
        plain_lines.append(brand_model)
    plain_lines.extend([
        f"Category: {category or '—'}",
        f"Daily rate: {rate}",
        f"Seats: {seats or '—'} · {transmission or '—'} · {fuel or '—'}",
        "",
        f"View & book: {detail_url}",
        f"Browse fleet: {fleet_url}",
        "",
        f"Unsubscribe: {unsubscribe_url}",
        "",
        f"— {company}",
    ])
    plain = "\n".join(plain_lines) + "\n"

    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/></head>
<body style="margin:0;padding:0;background:#f4f4f5;font-family:Arial,Helvetica,sans-serif;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="padding:32px 16px;background:#f4f4f5;">
<tr><td align="center">
<table role="presentation" width="100%" style="max-width:600px;background:#fff;border:1px solid #e5e5e5;border-radius:8px;overflow:hidden;">
<tr><td style="background:#0a0a0a;padding:28px 32px;border-bottom:4px solid #E60000;">
<div style="font-size:11px;letter-spacing:0.2em;text-transform:uppercase;color:#a3a3a3;margin-bottom:8px;">Fleet alert</div>
<div style="font-size:22px;font-weight:700;color:#fff;">{_esc(headline)}</div>
<div style="font-size:14px;color:#d4d4d4;margin-top:6px;">{_esc(company)}</div>
</td></tr>
<tr><td style="padding:32px;">
<p style="margin:0 0 16px;font-size:16px;color:#171717;">Hello <strong>{_esc(subscriber_name or 'there')}</strong>,</p>
<p style="margin:0 0 24px;font-size:15px;line-height:1.6;color:#525252;">A vehicle you may like is now available to book:</p>
<table role="presentation" width="100%" style="margin-bottom:24px;background:#fafafa;border:1px solid #e5e5e5;border-radius:8px;">
<tr><td style="padding:20px 24px;">
<div style="font-size:20px;font-weight:700;color:#171717;margin-bottom:4px;">{_esc(vname)}</div>
<div style="font-size:14px;color:#525252;margin-bottom:12px;">{_esc(f"{brand} {model}".strip() or category)}</div>
<div style="font-size:24px;font-weight:800;color:#E60000;margin-bottom:12px;">{rate}<span style="font-size:12px;font-weight:600;color:#737373;"> / day</span></div>
<div style="font-size:13px;color:#525252;">Seats: {_esc(seats or '—')} · {_esc(transmission or '—')} · {_esc(fuel or '—')}</div>
</td></tr></table>
<table role="presentation" cellspacing="0" cellpadding="0" style="margin-bottom:24px;">
<tr><td style="border-radius:6px;background:#E60000;">
<a href="{_esc(detail_url)}" style="display:inline-block;padding:14px 28px;font-size:14px;font-weight:700;color:#fff;text-decoration:none;text-transform:uppercase;letter-spacing:0.08em;">View vehicle</a>
</td></tr></table>
<p style="margin:0;font-size:13px;color:#737373;"><a href="{_esc(fleet_url)}" style="color:#E60000;">Browse full fleet</a></p>
</td></tr>
<tr><td style="padding:20px 32px;background:#fafafa;border-top:1px solid #e5e5e5;text-align:center;">
<p style="margin:0 0 8px;font-size:11px;color:#a3a3a3;">You subscribed to fleet alerts from {_esc(company)}.</p>
<p style="margin:0;font-size:11px;"><a href="{_esc(unsubscribe_url)}" style="color:#737373;">Unsubscribe</a></p>
</td></tr>
</table></td></tr></table>
</body></html>"""
    return plain, html


async def _notify_fleet_subscribers_new_vehicle(
    vehicle: Dict[str, Any],
    *,
    headline: str = "New vehicle on our fleet",
) -> None:
    status = (vehicle.get("status") or "").strip()
    if status == "out_of_service":
        return
    vid = str(vehicle.get("id") or "").strip()
    if not vid:
        return

    try:
        subs = await mysql_doc_list("fleet_subscribers", 5000)
    except Exception:
        logger.exception("fleet alert: list subscribers failed")
        return

    active = [
        s
        for s in subs
        if s.get("active", True) is not False
        and s.get("alerts_vehicles", True) is not False
        and str(s.get("email") or "").strip()
    ]
    if not active:
        return

    settings = await _effective_settings_doc()
    company = str(settings.get("company_name") or "Car Rental").strip()
    currency = str(settings.get("currency") or "USD").strip()
    base = await _password_reset_frontend_url()
    fleet_url = f"{base}/fleet"
    subject = f"{company} — {headline}: {vehicle.get('name') or 'New vehicle'}"

    sent = 0
    for sub in active:
        email = str(sub.get("email") or "").strip().lower()
        token = str(sub.get("unsubscribe_token") or "").strip()
        if not token:
            continue
        unsub = f"{base}/fleet-unsubscribe?token={quote(token)}"
        name = str(sub.get("name") or "").strip() or email.split("@")[0]
        plain, html = _build_new_vehicle_alert_email(
            subscriber_name=name,
            company=company,
            vehicle=vehicle,
            fleet_url=fleet_url,
            unsubscribe_url=unsub,
            currency=currency,
            headline=headline,
        )
        if await _send_marketing_email(email, subject, plain, html):
            sent += 1
    logger.info("fleet vehicle alert sent to %s/%s subscribers for vehicle %s", sent, len(active), vid)


async def _resolve_booking_guest_contact(booking: Dict[str, Any]) -> Tuple[str, str]:
    """Return (email, display_name) for the person who booked."""
    email = str(booking.get("guest_email_snapshot") or "").strip().lower()
    name = str(booking.get("guest_name_snapshot") or "").strip()
    cid = str(booking.get("customer_id") or "").strip()
    if cid and (not email or not name):
        try:
            customer = await mysql_doc_find_one("customers", cid)
        except Exception:
            customer = None
        if customer:
            if not email:
                email = str(customer.get("email") or "").strip().lower()
            if not name:
                name = str(customer.get("full_name") or "").strip()
    return email, name or "Guest"


def _normalize_smtp_host(raw: str) -> str:
    """Strip URL scheme/path — SMTP host must be a hostname, not https://…"""
    h = (raw or "").strip()
    if h.lower().startswith("https://"):
        h = h[8:]
    elif h.lower().startswith("http://"):
        h = h[7:]
    return h.strip().rstrip("/")


def _parse_bool_setting(value: Any, *, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _resolve_smtp_config(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Merge DB settings with SMTP_* / SMTP_PASS environment variables (env wins when set)."""
    env_host = os.environ.get("SMTP_HOST")
    env_port = os.environ.get("SMTP_PORT")
    env_secure = os.environ.get("SMTP_SECURE")
    env_user = os.environ.get("SMTP_USER")
    env_pass = os.environ.get("SMTP_PASSWORD") or os.environ.get("SMTP_PASS")

    host = _normalize_smtp_host(
        (env_host if env_host and str(env_host).strip() else None)
        or settings.get("smtp_host")
        or ""
    )
    user = str(
        (env_user if env_user and str(env_user).strip() else None)
        or settings.get("smtp_user")
        or ""
    ).strip()
    password = str(
        (env_pass if env_pass and str(env_pass).strip() else None)
        or settings.get("smtp_password")
        or ""
    ).strip()

    if env_port is not None and str(env_port).strip():
        port_raw = env_port
    else:
        port_raw = settings.get("smtp_port") or 465
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        port = 465

    if env_secure is not None and str(env_secure).strip():
        use_ssl = _parse_bool_setting(env_secure, default=True)
    elif settings.get("smtp_secure") is not None:
        use_ssl = _parse_bool_setting(settings.get("smtp_secure"), default=True)
    else:
        use_ssl = port == 465
    if port == 465:
        use_ssl = True

    from_addr = str(settings.get("company_email") or user or "noreply@localhost").strip()
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "use_ssl": use_ssl,
        "from_addr": from_addr,
    }


def _smtp_delivery_attempts(host: str, port: int, use_ssl: bool, user: str) -> List[Tuple[str, int, bool]]:
    """Host/port/ssl combinations to try (shared hosting often requires SSL:465)."""
    hosts: List[str] = []
    for h in (host,):
        if h and h not in hosts:
            hosts.append(h)
    if user and "@" in user:
        domain = user.split("@", 1)[1].strip().lower()
        mail_host = f"mail.{domain}"
        if mail_host not in hosts:
            hosts.append(mail_host)

    plans: List[Tuple[str, int, bool]] = []
    for h in hosts:
        plans.append((h, port, use_ssl))
        if port == 587 and not use_ssl:
            plans.append((h, 465, True))
        elif port == 465 and use_ssl:
            plans.append((h, 587, False))
    # de-dupe preserving order
    seen: Set[Tuple[str, int, bool]] = set()
    out: List[Tuple[str, int, bool]] = []
    for p in plans:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _send_smtp_email_sync(
    host: str,
    port: int,
    user: str,
    password: str,
    from_addr: str,
    to_addr: str,
    subject: str,
    body: str,
    *,
    html_body: Optional[str] = None,
    use_ssl: bool = False,
) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg.set_content(body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    sender = from_addr
    if user and "@" in user and from_addr != user:
        sender = user
        msg.replace_header("From", sender)

    ctx = ssl.create_default_context()
    last_err: Optional[Exception] = None
    for try_host, try_port, try_ssl in _smtp_delivery_attempts(host, port, use_ssl, user):
        try:
            if try_ssl:
                with smtplib.SMTP_SSL(try_host, try_port, timeout=60, context=ctx) as server:
                    if user and password:
                        server.login(user, password)
                    server.send_message(msg, from_addr=sender, to_addrs=[to_addr])
            else:
                with smtplib.SMTP(try_host, try_port, timeout=60) as server:
                    server.ehlo()
                    try:
                        server.starttls(context=ctx)
                        server.ehlo()
                    except smtplib.SMTPException:
                        pass
                    if user and password:
                        server.login(user, password)
                    server.send_message(msg, from_addr=sender, to_addrs=[to_addr])
            logger.info(
                "SMTP sent to %s via %s:%s ssl=%s",
                to_addr,
                try_host,
                try_port,
                try_ssl,
            )
            return
        except Exception as exc:
            last_err = exc
            logger.warning(
                "SMTP attempt failed (%s:%s ssl=%s): %s",
                try_host,
                try_port,
                try_ssl,
                exc,
            )
    if last_err:
        raise last_err
    raise RuntimeError("SMTP delivery failed with no attempts")


async def _notify_booking_status_change(
    booking: Dict[str, Any],
    *,
    old_status: str,
    new_status: str,
) -> bool:
    """Email the guest when booking status changes. Returns True if sent."""
    old_s = (old_status or "").strip().lower()
    new_s = (new_status or "").strip().lower()
    if not new_s or old_s == new_s:
        return False
    if new_s not in BOOKING_STATUS_VALUES:
        return False

    to_email, guest_name = await _resolve_booking_guest_contact(booking)
    if not to_email or "@" not in to_email:
        logger.warning("booking status email skipped: no guest email on booking %s", booking.get("id"))
        return False

    settings = await _effective_settings_doc()
    smtp = _resolve_smtp_config(settings)
    host = smtp["host"]
    user = smtp["user"]
    password = smtp["password"]
    port = smtp["port"]
    use_ssl = smtp["use_ssl"]
    from_addr = smtp["from_addr"]
    company = str(settings.get("company_name") or "Car Rental").strip()

    if not host:
        logger.warning("booking status email skipped: SMTP host not configured")
        return False

    logger.info(
        "booking status email: %s -> %s via %s:%s ssl=%s",
        from_addr,
        to_email,
        host,
        port,
        use_ssl,
    )

    vehicle = str(booking.get("vehicle_name_snapshot") or "your selected vehicle").strip()
    pickup = str(booking.get("pickup_date") or "")[:10]
    ret = str(booking.get("return_date") or "")[:10]
    booking_ref = str(booking.get("id") or "")[:8]

    subject = f"{company} — booking update ({_booking_status_label(new_s)})"
    plain_body, html_body = _build_booking_status_email(
        guest_name=guest_name,
        company=company,
        booking_ref=booking_ref,
        vehicle=vehicle,
        pickup=pickup,
        return_date=ret,
        old_status=old_s,
        new_status=new_s,
        company_phone=str(settings.get("company_phone") or "").strip(),
        company_email=str(settings.get("company_email") or from_addr).strip(),
    )

    try:
        import asyncio

        await asyncio.to_thread(
            _send_smtp_email_sync,
            host,
            port,
            user,
            password,
            from_addr,
            to_email,
            subject,
            plain_body,
            html_body=html_body,
            use_ssl=use_ssl,
        )
        logger.info("booking status email sent to %s for booking %s", to_email, booking.get("id"))
        return True
    except Exception:
        logger.exception("booking status email failed for %s", to_email)
        return False


async def _notify_destination_booking_status_change(
    booking: Dict[str, Any],
    *,
    old_status: str,
    new_status: str,
) -> bool:
    """Email the guest when a destination package booking status changes. Returns True if sent."""
    old_s = (old_status or "").strip().lower()
    new_s = (new_status or "").strip().lower()
    if not new_s or old_s == new_s:
        return False
    if new_s not in BOOKING_STATUS_VALUES:
        return False

    to_email, guest_name = await _resolve_booking_guest_contact(booking)
    if not to_email or "@" not in to_email:
        logger.warning(
            "destination booking status email skipped: no guest email on booking %s",
            booking.get("id"),
        )
        return False

    settings = await _effective_settings_doc()
    smtp = _resolve_smtp_config(settings)
    host = smtp["host"]
    user = smtp["user"]
    password = smtp["password"]
    port = smtp["port"]
    use_ssl = smtp["use_ssl"]
    from_addr = smtp["from_addr"]
    company = str(settings.get("company_name") or "Canvas Tours Africa").strip()

    if not host:
        logger.warning("destination booking status email skipped: SMTP host not configured")
        return False

    package = str(booking.get("destination_title_snapshot") or "your destination package").strip()
    travel = str(booking.get("travel_date") or "")[:10]
    party = int(booking.get("party_size") or 1)
    booking_ref = str(booking.get("id") or "")[:8]
    price_currency = str(booking.get("price_currency_snapshot") or "USD").strip()

    subject = f"{company} — package booking update ({_booking_status_label(new_s)})"
    plain_body, html_body = _build_destination_booking_status_email(
        guest_name=guest_name,
        company=company,
        booking_ref=booking_ref,
        package_title=package,
        travel_date=travel,
        party_size=party,
        total_amount=booking.get("total_amount"),
        price_currency=price_currency,
        old_status=old_s,
        new_status=new_s,
        company_phone=str(settings.get("company_phone") or "").strip(),
        company_email=str(settings.get("company_email") or from_addr).strip(),
    )

    try:
        import asyncio

        await asyncio.to_thread(
            _send_smtp_email_sync,
            host,
            port,
            user,
            password,
            from_addr,
            to_email,
            subject,
            plain_body,
            html_body=html_body,
            use_ssl=use_ssl,
        )
        logger.info(
            "destination booking status email sent to %s for booking %s",
            to_email,
            booking.get("id"),
        )
        return True
    except Exception:
        logger.exception("destination booking status email failed for %s", to_email)
        return False


async def _booking_on_updated(existing: Dict[str, Any], updated: Dict[str, Any]) -> None:
    old = str(existing.get("status") or "").strip()
    new = str(updated.get("status") or "").strip()
    if old != new:
        await _notify_booking_status_change(updated, old_status=old, new_status=new)


async def _destination_booking_on_updated(existing: Dict[str, Any], updated: Dict[str, Any]) -> None:
    old = str(existing.get("status") or "").strip()
    new = str(updated.get("status") or "").strip()
    if old != new:
        await _notify_destination_booking_status_change(updated, old_status=old, new_status=new)

# ---------- Generic CRUD Factory ----------
def make_crud_routes(name: str, collection: str, model_cls, on_updated=None, on_created=None):
    @api_router.get(f"/{name}")
    async def list_items(user=Depends(get_current_user), q: Optional[str] = None, status: Optional[str] = None, limit: int = 500):
        items = await mysql_doc_list(collection, limit, status=status, eq_filters=None)
        if q:
            ql = q.lower()
            items = [i for i in items if any(ql in str(v).lower() for v in i.values())]
        return items

    @api_router.post(f"/{name}")
    async def create_item(payload: model_cls, user=Depends(get_current_user)):
        doc = payload.model_dump()
        doc["id"] = str(uuid.uuid4())
        doc["created_at"] = now_iso()
        doc["updated_at"] = now_iso()
        await mysql_doc_insert(collection, doc)
        await log_activity(user["email"], f"create_{name}", doc["id"])
        doc.pop("_id", None)
        if on_created:
            try:
                await on_created(doc)
            except Exception:
                logger.exception("on_created hook failed for %s/%s", name, doc.get("id"))
        return doc

    @api_router.get(f"/{name}/{{item_id}}")
    async def get_item(item_id: str, user=Depends(get_current_user)):
        item = await mysql_doc_find_one(collection, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="Not found")
        return item

    @api_router.put(f"/{name}/{{item_id}}")
    async def update_item(item_id: str, payload: model_cls, user=Depends(get_current_user)):
        existing = await mysql_doc_find_one(collection, item_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Not found")
        # Only merge fields the client actually sent — avoids wiping omitted optionals with null defaults.
        doc = {**existing, **payload.model_dump(exclude_unset=True)}
        doc["updated_at"] = now_iso()
        await mysql_doc_update(collection, item_id, doc)
        await log_activity(user["email"], f"update_{name}", item_id)
        updated = await mysql_doc_find_one(collection, item_id)
        if on_updated and updated:
            try:
                await on_updated(existing, updated)
            except Exception:
                logger.exception("on_updated hook failed for %s/%s", name, item_id)
        return updated

    @api_router.delete(f"/{name}/{{item_id}}")
    async def delete_item(item_id: str, user=Depends(get_current_user)):
        n = await mysql_doc_delete(collection, item_id)
        if n == 0:
            raise HTTPException(status_code=404, detail="Not found")
        await log_activity(user["email"], f"delete_{name}", item_id)
        return {"ok": True}

    return list_items, create_item, get_item, update_item, delete_item


async def _vehicle_on_created(doc: Dict[str, Any]) -> None:
    import asyncio

    asyncio.create_task(_notify_fleet_subscribers_new_vehicle(doc))


async def _vehicle_on_updated(existing: Dict[str, Any], updated: Dict[str, Any]) -> None:
    import asyncio

    old_st = (existing.get("status") or "").strip()
    new_st = (updated.get("status") or "").strip()
    if old_st != new_st and new_st == "available" and old_st in ("maintenance", "out_of_service", "reserved", ""):
        asyncio.create_task(_notify_fleet_subscribers_new_vehicle(updated, headline="Back on fleet"))


@api_router.get("/vehicles/categories")
async def list_vehicle_categories(user=Depends(get_current_user)):
    """Master vehicle category list (settings) merged with categories in use on fleet vehicles."""
    merged, usage = await _merged_vehicle_categories()
    return {"categories": merged, "usage": usage}


@api_router.put("/vehicles/categories")
async def update_vehicle_categories(payload: VehicleCategoriesUpdateIn, user=Depends(get_current_user)):
    """Update saved category list; optional rename map updates all matching vehicles."""
    merged, usage = await _update_vehicle_field_options(
        vehicle_field="category",
        settings_key="vehicle_categories",
        defaults=DEFAULT_VEHICLE_CATEGORIES,
        options=payload.categories,
        rename=payload.rename,
        activity="update_vehicle_categories",
        user_email=user["email"],
    )
    return {"categories": merged, "usage": usage}


@api_router.get("/vehicles/transmissions")
async def list_vehicle_transmissions(user=Depends(get_current_user)):
    """Master transmission list (settings) merged with values in use on fleet vehicles."""
    merged, usage = await _merged_vehicle_transmissions()
    return {"transmissions": merged, "usage": usage}


@api_router.put("/vehicles/transmissions")
async def update_vehicle_transmissions(payload: VehicleTransmissionsUpdateIn, user=Depends(get_current_user)):
    """Update saved transmission list; optional rename map updates all matching vehicles."""
    merged, usage = await _update_vehicle_field_options(
        vehicle_field="transmission",
        settings_key="vehicle_transmissions",
        defaults=DEFAULT_VEHICLE_TRANSMISSIONS,
        options=payload.transmissions,
        rename=payload.rename,
        activity="update_vehicle_transmissions",
        user_email=user["email"],
    )
    return {"transmissions": merged, "usage": usage}


# Register CRUD endpoints
make_crud_routes("vehicles", "vehicles", VehicleIn, on_created=_vehicle_on_created, on_updated=_vehicle_on_updated)
make_crud_routes("bookings", "bookings", BookingIn, on_updated=_booking_on_updated)
make_crud_routes(
    "destination-bookings",
    "destination_bookings",
    DestinationBookingIn,
    on_updated=_destination_booking_on_updated,
)
make_crud_routes("customers", "customers", CustomerIn)
make_crud_routes("drivers", "drivers", DriverIn)
make_crud_routes("branches", "branches", BranchIn)
make_crud_routes("maintenance", "maintenance", MaintenanceIn)
make_crud_routes("payments", "payments", PaymentIn)
make_crud_routes("promotions", "promotions", PromotionIn)
make_crud_routes("reviews", "reviews", ReviewIn)
make_crud_routes("blogs", "blogs", BlogIn)
make_crud_routes("tickets", "tickets", TicketIn)
make_crud_routes("notifications", "notifications", NotificationIn)
make_crud_routes("cms_pages", "cms_pages", CMSPageIn)
make_crud_routes("vehicle_inspections", "vehicle_inspections", VehicleInspectionIn)
make_crud_routes("team_members", "team_members", TeamMemberIn)
make_crud_routes("testimonials", "testimonials", TestimonialIn)
make_crud_routes("service-cards", "marketing_services", MarketingServiceIn)
make_crud_routes("marketing-services", "marketing_services", MarketingServiceIn)
make_crud_routes("destinations", "marketing_destinations", MarketingDestinationIn)
make_crud_routes("contact-messages", "contact_messages", ContactMessageIn)


class BookingStatusPatchIn(BaseModel):
    status: str = Field(..., min_length=1, max_length=32)


@api_router.patch("/bookings/{item_id}/status")
async def patch_booking_status(
    item_id: str,
    payload: BookingStatusPatchIn,
    user=Depends(get_current_user),
):
    """Update booking status from admin table dropdown; notifies guest by email when status changes."""
    existing = await mysql_doc_find_one("bookings", item_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    new_status = payload.status.strip().lower()
    if new_status not in BOOKING_STATUS_VALUES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status. Use one of: {', '.join(BOOKING_STATUS_VALUES)}",
        )
    old_status = str(existing.get("status") or "").strip()
    if old_status == new_status:
        return existing
    doc = {**existing, "status": new_status, "updated_at": now_iso()}
    await mysql_doc_update("bookings", item_id, doc)
    await log_activity(user["email"], "update_bookings_status", item_id)
    updated = await mysql_doc_find_one("bookings", item_id)
    if not updated:
        raise HTTPException(status_code=500, detail="Update incomplete")
    email_sent = await _notify_booking_status_change(
        updated, old_status=old_status, new_status=new_status
    )
    out = {**updated, "status_email_sent": email_sent}
    return out


@api_router.patch("/destination-bookings/{item_id}/status")
async def patch_destination_booking_status(
    item_id: str,
    payload: BookingStatusPatchIn,
    user=Depends(get_current_user),
):
    """Update destination package booking status from admin table dropdown."""
    existing = await mysql_doc_find_one("destination_bookings", item_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Not found")
    new_status = payload.status.strip().lower()
    if new_status not in BOOKING_STATUS_VALUES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status. Use one of: {', '.join(BOOKING_STATUS_VALUES)}",
        )
    old_status = str(existing.get("status") or "").strip()
    if old_status == new_status:
        return existing
    doc = {**existing, "status": new_status, "updated_at": now_iso()}
    await mysql_doc_update("destination_bookings", item_id, doc)
    await log_activity(user["email"], "update_destination_bookings_status", item_id)
    updated = await mysql_doc_find_one("destination_bookings", item_id)
    if not updated:
        raise HTTPException(status_code=500, detail="Update incomplete")
    email_sent = await _notify_destination_booking_status_change(
        updated, old_status=old_status, new_status=new_status
    )
    return {**updated, "status_email_sent": email_sent}

# ---------- Object Storage ----------
STORAGE_URL = "https://integrations.emergentagent.com/objstore/api/v1/storage"
APP_NAME = "carrental"
storage_key: Optional[str] = None
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB
MAX_VIDEO_FILE_SIZE = 60 * 1024 * 1024  # 60 MB
ALLOWED_IMAGE_CONTENT_TYPES = {
    "image/jpeg", "image/png", "image/webp", "image/gif", "application/pdf",
}
ALLOWED_VIDEO_CONTENT_TYPES = {
    "video/mp4",
    "video/webm",
    "video/quicktime",
    "video/x-msvideo",
    "video/x-m4v",
}
ALLOWED_CONTENT_TYPES = ALLOWED_IMAGE_CONTENT_TYPES | ALLOWED_VIDEO_CONTENT_TYPES


def _safe_local_upload_path(storage_path: str) -> Path:
    """Resolve storage_path under LOCAL_UPLOAD_ROOT (blocks path traversal)."""
    normalized = (storage_path or "").replace("\\", "/").strip().lstrip("/")
    if not normalized:
        raise HTTPException(status_code=400, detail="Invalid path")
    base = LOCAL_UPLOAD_ROOT.resolve()
    full = (base / normalized).resolve()
    try:
        full.relative_to(base)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid path")
    return full


def try_read_local_upload(storage_path: str) -> Optional[Tuple[bytes, str]]:
    """Return (bytes, content_type) if file exists on disk under local_uploads/."""
    try:
        p = _safe_local_upload_path(storage_path)
    except HTTPException:
        return None
    if not p.is_file():
        return None
    data = p.read_bytes()
    ext = p.suffix.lower()
    ct = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".pdf": "application/pdf",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".m4v": "video/x-m4v",
        ".avi": "video/x-msvideo",
    }.get(ext, "application/octet-stream")
    return data, ct


def save_local_upload(storage_path: str, content: bytes) -> None:
    """Persist bytes on server disk (used when remote object storage is unavailable)."""
    p = _safe_local_upload_path(storage_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)


def fetch_file_bytes(storage_path: str) -> Tuple[bytes, str]:
    """Load file from local disk if present, otherwise from remote object storage."""
    local = try_read_local_upload(storage_path)
    if local:
        return local
    return get_object(storage_path)


def _fetch_public_asset_bytes(storage_path: str) -> Tuple[bytes, str]:
    """Load allowlisted public asset; map storage/network failures to 404."""
    try:
        return fetch_file_bytes(storage_path)
    except HTTPException as exc:
        if exc.status_code == 404:
            raise HTTPException(status_code=404, detail="Asset not found") from None
        logger.warning(
            "public asset fetch HTTP %s path=%s detail=%s",
            exc.status_code,
            storage_path,
            exc.detail,
        )
        raise HTTPException(status_code=404, detail="Asset not found") from None
    except Exception:
        logger.exception("public asset fetch failed path=%s", storage_path)
        raise HTTPException(status_code=404, detail="Asset not found") from None


def init_storage() -> Optional[str]:
    global storage_key
    if storage_key:
        return storage_key
    key = os.environ.get("EMERGENT_LLM_KEY")
    if not key:
        logger.warning("EMERGENT_LLM_KEY not set; object storage disabled")
        return None
    try:
        resp = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": key}, timeout=30)
        resp.raise_for_status()
        storage_key = resp.json()["storage_key"]
        logger.info("Object storage initialized")
        return storage_key
    except Exception as e:
        logger.error(f"Storage init failed: {e}")
        return None

def put_object(path: str, data: bytes, content_type: str) -> dict:
    key = init_storage()
    if not key:
        raise HTTPException(status_code=503, detail="Storage not configured")
    resp = requests.put(
        f"{STORAGE_URL}/objects/{path}",
        headers={"X-Storage-Key": key, "Content-Type": content_type},
        data=data, timeout=120,
    )
    if resp.status_code == 403:
        # refresh key and retry once
        global storage_key
        storage_key = None
        key = init_storage()
        resp = requests.put(
            f"{STORAGE_URL}/objects/{path}",
            headers={"X-Storage-Key": key, "Content-Type": content_type},
            data=data, timeout=120,
        )
    resp.raise_for_status()
    return resp.json()

def get_object(path: str) -> tuple:
    key = init_storage()
    if not key:
        raise HTTPException(status_code=503, detail="Storage not configured")
    try:
        resp = requests.get(
            f"{STORAGE_URL}/objects/{path}",
            headers={"X-Storage-Key": key}, timeout=60,
        )
    except requests.RequestException as e:
        logger.error("Storage GET failed for %s: %s", path, e)
        raise HTTPException(status_code=503, detail="Storage unavailable") from None
    if resp.status_code == 403:
        global storage_key
        storage_key = None
        key = init_storage()
        try:
            resp = requests.get(
                f"{STORAGE_URL}/objects/{path}",
                headers={"X-Storage-Key": key}, timeout=60,
            )
        except requests.RequestException as e:
            logger.error("Storage GET retry failed for %s: %s", path, e)
            raise HTTPException(status_code=503, detail="Storage unavailable") from None
    if resp.status_code == 404:
        raise HTTPException(status_code=404, detail="File not found")
    resp.raise_for_status()
    return resp.content, resp.headers.get("Content-Type", "application/octet-stream")

@api_router.post("/uploads")
async def upload_file(
    file: UploadFile = File(...),
    folder: str = Query(
        "misc",
        description="Sub-folder, e.g. destinations, destinations/hero, vehicles/{id}, about, branding",
    ),
    user=Depends(get_current_user),
):
    content = await file.read()
    ct = (file.content_type or "application/octet-stream").strip().lower()
    ext = (file.filename or "file.bin").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else "bin"
    if ct in ("application/octet-stream", "binary/octet-stream", ""):
        ct = {
            "jpg": "image/jpeg",
            "jpeg": "image/jpeg",
            "png": "image/png",
            "gif": "image/gif",
            "webp": "image/webp",
            "pdf": "application/pdf",
            "mp4": "video/mp4",
            "webm": "video/webm",
            "mov": "video/quicktime",
            "m4v": "video/x-m4v",
            "avi": "video/x-msvideo",
        }.get(ext, ct)
    if ct in ALLOWED_VIDEO_CONTENT_TYPES:
        max_size = MAX_VIDEO_FILE_SIZE
    elif ct in ALLOWED_IMAGE_CONTENT_TYPES:
        max_size = MAX_FILE_SIZE
    else:
        raise HTTPException(status_code=415, detail=f"Content type '{ct}' not allowed")
    if len(content) > max_size:
        raise HTTPException(
            status_code=413,
            detail=f"File too large (max {max_size // 1024 // 1024} MB)",
        )
    safe_folder = folder.strip("/").replace("..", "")
    path = f"{APP_NAME}/{safe_folder}/{uuid.uuid4()}.{ext}"
    file_id = str(uuid.uuid4())
    storage_path = path
    try:
        result = put_object(path, content, ct)
        storage_path = result.get("path") or path
    except Exception as e:
        logger.warning(
            "Object storage upload failed (%s); file will be kept in local_uploads/ only.",
            e,
        )
    save_local_upload(storage_path, content)
    await mysql_file_insert({
        "id": file_id,
        "storage_path": storage_path,
        "original_filename": file.filename,
        "content_type": ct,
        "size": len(content),
        "uploaded_by": user["email"],
        "is_deleted": False,
        "created_at": now_iso(),
    })
    return {
        "id": file_id,
        "path": storage_path,
        "url": f"/api/files/{storage_path}",
        "content_type": ct,
        "size": len(content),
        "original_filename": file.filename,
    }

@api_router.get("/files/{path:path}")
async def serve_file(path: str, request: Request, auth: Optional[str] = Query(None)):
    # Allow either Authorization header OR ?auth=token query param (for <img src>)
    token = None
    if auth:
        token = auth
    else:
        ah = request.headers.get("Authorization", "")
        if ah.startswith("Bearer "):
            token = ah[7:]
        else:
            token = request.cookies.get("access_token")
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = jwt.decode(token, get_jwt_secret(), algorithms=[JWT_ALGORITHM])
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Invalid token")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

    record = await mysql_file_find_by_path(path)
    if not record:
        raise HTTPException(status_code=404, detail="File not found")
    data, ct = fetch_file_bytes(path)
    return Response(content=data, media_type=record.get("content_type", ct))

@api_router.delete("/uploads/{file_id}")
async def delete_file(file_id: str, user=Depends(get_current_user)):
    n = await mysql_file_soft_delete(file_id)
    if n == 0:
        raise HTTPException(status_code=404, detail="Not found")
    await log_activity(user["email"], "delete_file", file_id)
    return {"ok": True}

# ---------- Dashboard Stats ----------
@api_router.get("/dashboard/stats")
async def dashboard_stats(user=Depends(get_current_user)):
    vehicles = await mysql_doc_list("vehicles", 2000)
    bookings = await mysql_doc_list("bookings", 5000)
    customers_count = await mysql_doc_count("customers")
    drivers = await mysql_doc_list("drivers", 1000)
    payments = await mysql_doc_list("payments", 5000)

    total_cars = len(vehicles)
    available = sum(1 for v in vehicles if v.get("status") == "available")
    rented = sum(1 for v in vehicles if v.get("status") == "rented")
    maintenance = sum(1 for v in vehicles if v.get("status") == "maintenance")

    active_bookings = sum(1 for b in bookings if b.get("status") in ("confirmed", "ongoing"))
    completed_rentals = sum(1 for b in bookings if b.get("status") == "completed")
    pending_requests = sum(1 for b in bookings if b.get("status") == "pending")

    total_revenue = sum(p.get("amount", 0) for p in payments if p.get("type") == "payment" and p.get("status") == "completed")
    pending_payments = sum(1 for p in payments if p.get("status") == "pending")

    available_drivers = sum(1 for d in drivers if d.get("is_available"))

    # Revenue by month (last 6)
    revenue_by_month: Dict[str, float] = {}
    for p in payments:
        if p.get("type") != "payment" or p.get("status") != "completed":
            continue
        ts = p.get("created_at", "")
        if len(ts) >= 7:
            key = ts[:7]
            revenue_by_month[key] = revenue_by_month.get(key, 0) + float(p.get("amount", 0))
    revenue_chart = sorted([{"month": k, "revenue": round(v, 2)} for k, v in revenue_by_month.items()], key=lambda x: x["month"])[-6:]

    # Bookings by status
    booking_status_chart = []
    for st in ["pending", "confirmed", "ongoing", "completed", "cancelled"]:
        booking_status_chart.append({"status": st.capitalize(), "count": sum(1 for b in bookings if b.get("status") == st)})

    # Most rented vehicle (by booking count)
    veh_count: Dict[str, int] = {}
    for b in bookings:
        vid = b.get("vehicle_id")
        if vid:
            veh_count[vid] = veh_count.get(vid, 0) + 1
    most_rented = None
    if veh_count:
        top_id = max(veh_count, key=veh_count.get)
        v = next((x for x in vehicles if x["id"] == top_id), None)
        if v:
            most_rented = {"name": v["name"], "bookings": veh_count[top_id]}

    # Category distribution
    cat_chart: Dict[str, int] = {}
    for b in bookings:
        v = next((x for x in vehicles if x["id"] == b.get("vehicle_id")), None)
        if v:
            cat = v.get("category", "Other")
            cat_chart[cat] = cat_chart.get(cat, 0) + 1
    category_chart = [{"category": k, "count": v} for k, v in cat_chart.items()]

    # Recent activity
    activities = await mysql_activity_list(20)

    return {
        "total_cars": total_cars,
        "available_cars": available,
        "rented_cars": rented,
        "maintenance_cars": maintenance,
        "total_customers": customers_count,
        "active_bookings": active_bookings,
        "completed_rentals": completed_rentals,
        "pending_requests": pending_requests,
        "total_revenue": round(total_revenue, 2),
        "pending_payments": pending_payments,
        "available_drivers": available_drivers,
        "total_drivers": len(drivers),
        "website_visitors": 12483,  # placeholder traffic counter
        "most_rented": most_rented,
        "revenue_chart": revenue_chart,
        "booking_status_chart": booking_status_chart,
        "category_chart": category_chart,
        "activities": activities,
    }

# ---------- Activity Logs / Settings ----------
@api_router.get("/activity-logs")
async def get_activity_logs(user=Depends(get_current_user), limit: int = 100):
    return await mysql_activity_list(limit)


def _settings_default_dict() -> Dict[str, Any]:
    d = SettingsIn().model_dump()
    d["id"] = "global"
    return d


async def _effective_settings_doc() -> Dict[str, Any]:
    s = await mysql_settings_get()
    if not s:
        return {**_settings_default_dict(), "updated_at": now_iso()}
    out = {**_settings_default_dict(), **s}
    out["currency"] = "USD"
    return out


@api_router.get("/branding")
async def get_public_branding():
    """Public: company name / logo / contact / footer copy for marketing sites (no auth)."""
    try:
        doc = await _effective_settings_doc()

        def _s(key: str) -> str:
            return str(doc.get(key) or "").strip()

        social: Dict[str, str] = {}
        for key, doc_key in (
            ("facebook", "social_facebook_url"),
            ("twitter", "social_twitter_url"),
            ("x", "social_twitter_url"),
            ("instagram", "social_instagram_url"),
            ("linkedin", "social_linkedin_url"),
            ("youtube", "social_youtube_url"),
            ("whatsapp", "social_whatsapp_url"),
            ("tiktok", "social_tiktok_url"),
        ):
            u = _s(doc_key)
            if u and key not in social:
                social[key] = u
        legacy = doc.get("social_links")
        if isinstance(legacy, dict):
            for k2 in (
                "facebook",
                "twitter",
                "x",
                "instagram",
                "linkedin",
                "youtube",
                "whatsapp",
                "tiktok",
            ):
                v = legacy.get(k2)
                if v and str(v).strip() and k2 not in social:
                    social[k2] = str(v).strip()

        footer_tagline = _s("footer_tagline") or None
        footer_description = _s("footer_description") or None
        if footer_tagline is None or footer_description is None:
            try:
                cms_items = await mysql_doc_list("cms_pages", 2000)
                about = next(
                    (
                        d
                        for d in cms_items
                        if str(d.get("key", "")).strip().lower() == "about"
                    ),
                    None,
                )
                if about and about.get("is_published"):
                    about_title = str(about.get("title") or "").strip()
                    if footer_tagline is None and about_title:
                        footer_tagline = about_title
                    if footer_description is None:
                        excerpt = _cms_plain_excerpt(str(about.get("content") or ""), 320)
                        if excerpt:
                            footer_description = excerpt
                        else:
                            sd = str(about.get("seo_description") or "").strip()
                            if sd:
                                footer_description = sd
            except Exception:
                logger.debug(
                    "get_public_branding: optional CMS about fallback failed",
                    exc_info=True,
                )

        footer_description = _normalize_footer_blurb(footer_description)

        return {
            "company_name": doc.get("company_name") or "NovaCar Admin",
            "logo_url": _sanitize_browser_url(doc.get("logo_url")),
            "currency": "USD",
            "updated_at": doc.get("updated_at"),
            "footer_tagline": footer_tagline,
            "footer_description": footer_description,
            "footer_credit_line": _s("footer_credit_line") or None,
            "business_hours_text": _s("business_hours_text") or None,
            "social_links": social,
            "company": {
                "phone": doc.get("company_phone"),
                "email": doc.get("company_email"),
                "description": _s("company_description") or None,
                "website_url": doc.get("website_url"),
                "address_line1": doc.get("address_line1"),
                "address_line2": doc.get("address_line2"),
                "city": doc.get("city"),
                "state_region": doc.get("state_region"),
                "postal_code": doc.get("postal_code"),
                "country": doc.get("country"),
            },
        }
    except Exception:
        logger.exception("get_public_branding: mysql/settings failed — returning defaults")
        return {
            "company_name": "NovaCar Admin",
            "logo_url": None,
            "currency": "USD",
            "updated_at": None,
            "footer_tagline": None,
            "footer_description": None,
            "footer_credit_line": None,
            "business_hours_text": None,
            "social_links": {},
            "company": {
                "phone": None,
                "email": None,
                "description": None,
                "website_url": None,
                "address_line1": None,
                "address_line2": None,
                "city": None,
                "state_region": None,
                "postal_code": None,
                "country": None,
            },
        }


def _resolved_branding_storage_path(logo_raw: str) -> Optional[str]:
    """Return object-store path under {APP_NAME}/branding/ or None if not an internal logo."""
    logo = (logo_raw or "").strip()
    if not logo or logo.startswith("http://") or logo.startswith("https://"):
        return None
    p = logo.strip()
    if "/api/files/" in p:
        idx = p.index("/api/files/")
        p = p[idx + len("/api/files/") :]
    p = p.lstrip("/")
    prefix = f"{APP_NAME}/branding/"
    if not p.startswith(prefix):
        return None
    return p


def _infer_public_api_base(request: Request) -> str:
    """Best-effort absolute origin for links returned to browsers (e.g. Django marketing site)."""
    env_base = os.environ.get("PUBLIC_API_BASE") or os.environ.get("API_PUBLIC_URL")
    if env_base and str(env_base).strip():
        return _force_https_public_base(str(env_base).strip().rstrip("/"))
    xf_proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    xf_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    if xf_host and any(s in xf_host.lower() for s in _PRODUCTION_HTTPS_HOST_SUFFIXES):
        xf_proto = "https"
    if xf_host:
        base = f"{xf_proto}://{xf_host}".rstrip("/")
    else:
        base = str(request.base_url).rstrip("/")
    return _force_https_public_base(base)


def _normalize_app_storage_path(raw: Optional[str], subfolder: str) -> Optional[str]:
    """Normalize stored file ref to `{APP_NAME}/{subfolder}/...` storage key."""
    if not raw or ".." in str(raw):
        return None
    p = str(raw).strip().replace("\\", "/")
    if p.startswith("http://") or p.startswith("https://"):
        return None
    if "/api/files/" in p:
        try:
            idx = p.index("/api/files/")
            p = p[idx + len("/api/files/") :]
        except ValueError:
            return None
    p = p.lstrip("/")
    folder = subfolder.strip("/")
    prefix = f"{APP_NAME}/{folder}/"
    if p.startswith(prefix):
        return p
    if p.startswith(f"{folder}/"):
        return f"{APP_NAME}/{p}"
    if "/" not in p and re.match(r"^[\w.-]+\.(jpe?g|png|webp|gif)$", p, re.I):
        return f"{prefix}{p}"
    return None


def _local_asset_exists(storage_path: str) -> bool:
    try:
        return _safe_local_upload_path(storage_path).is_file()
    except HTTPException:
        return False


async def _public_asset_url_is_servable(storage_path: str) -> bool:
    """True when the asset bytes exist locally or can be fetched from object storage."""
    if _local_asset_exists(storage_path):
        return True
    if not await mysql_file_find_by_path(storage_path):
        return False
    try:
        data, _ = fetch_file_bytes(storage_path)
        return bool(data)
    except HTTPException:
        return False


async def _public_list_media_url(
    request: Request,
    raw: Any,
    resolver,
    endpoint: str,
) -> Optional[str]:
    """Build a public asset URL only when the file is actually servable."""
    rs = str(raw or "").strip()
    if not rs:
        return None
    if rs.startswith(("http://", "https://")):
        if "/api/files/" in rs:
            inner = resolver(rs)
            if inner and await _public_asset_url_is_servable(inner):
                base = _infer_public_api_base(request)
                return _force_https_public_base(f"{base}/api/public/{endpoint}?path={quote(inner, safe='')}")
        return _force_https_public_base(rs)
    sp = resolver(rs)
    if not sp or not await _public_asset_url_is_servable(sp):
        return None
    base = _infer_public_api_base(request)
    return _force_https_public_base(f"{base}/api/public/{endpoint}?path={quote(sp, safe='')}")


async def _serve_public_image_asset(
    path: str,
    resolver,
    *,
    invalid_detail: str = "Invalid image path",
    not_found_detail: str = "Image not found",
) -> Response:
    storage = resolver(path)
    if not storage:
        raise HTTPException(status_code=404, detail=invalid_detail)
    record = await mysql_file_find_by_path(storage)
    data, ct = _fetch_public_asset_bytes(storage)
    if not data:
        raise HTTPException(status_code=404, detail=not_found_detail)
    mt = _public_image_media_type(storage, record, ct)
    return Response(content=data, media_type=mt)


def _public_image_media_type(storage_path: str, record: Optional[Dict[str, Any]], ct: str) -> str:
    mt = (record.get("content_type") if record else ct) or "application/octet-stream"
    mt = mt.strip() or "application/octet-stream"
    if mt == "application/octet-stream" and "." in storage_path:
        ext = storage_path.rsplit(".", 1)[-1].lower()
        mt = {
            "jpg": "image/jpeg",
            "jpeg": "image/jpeg",
            "png": "image/png",
            "webp": "image/webp",
            "gif": "image/gif",
            "mp4": "video/mp4",
            "webm": "video/webm",
            "mov": "video/quicktime",
            "m4v": "video/x-m4v",
            "avi": "video/x-msvideo",
        }.get(ext, mt)
    return mt


def _resolved_team_photo_storage_path(raw: str) -> Optional[str]:
    """Normalize team photo_path to storage key under {APP_NAME}/team/ (no auth public serve)."""
    return _normalize_app_storage_path(raw, "team")


def _resolved_blog_cover_storage_path(raw: Optional[str]) -> Optional[str]:
    """Normalize blog cover_image to storage key under {APP_NAME}/blogs/ (public serve)."""
    return _normalize_app_storage_path(raw, "blogs")


def _resolved_testimonial_profile_storage_path(raw: Optional[str]) -> Optional[str]:
    """Normalize profile_image to storage key under {APP_NAME}/testimonials/ (public serve)."""
    return _normalize_app_storage_path(raw, "testimonials")


def _resolved_about_image_storage_path(raw: Optional[str]) -> Optional[str]:
    """Normalize about page image path to storage key under {APP_NAME}/about/ (public serve)."""
    return _normalize_app_storage_path(raw, "about")


def _blog_slug_key(raw: Any) -> str:
    """Normalized compare key for blog slug / title / id lookups."""
    return re.sub(r"[^a-z0-9-]", "", str(raw or "").lower())[:160]


def _blog_slug_loose_key(raw: Any) -> str:
    """Letters and digits only — matches title URLs to hyphenated slugs."""
    return re.sub(r"[^a-z0-9]", "", str(raw or "").lower())[:160]


def _blog_slugify(raw: Any) -> str:
    """Canonical URL slug from a title or messy slug field."""
    s = re.sub(r"[^\w\s-]", "", str(raw or "").lower())
    s = re.sub(r"[-\s]+", "-", s).strip("-")
    return (s[:160] or "post")


def _blog_public_slug(b: Dict[str, Any]) -> str:
    stored = str(b.get("slug") or "").strip()
    if stored:
        slug = _blog_slugify(stored)
        if slug:
            return slug
    return _blog_slugify(b.get("title") or "post")


def _blog_matches_ref(b: Dict[str, Any], ref: str) -> bool:
    needle = _blog_slug_key(ref)
    loose = _blog_slug_loose_key(ref)
    if not needle and not loose:
        return False
    blog_id = str(b.get("id") or "").strip().lower()
    if blog_id and _blog_slug_key(blog_id) == needle:
        return True
    candidates = (
        _blog_public_slug(b),
        b.get("slug"),
        b.get("title"),
    )
    for candidate in candidates:
        if needle and _blog_slug_key(candidate) == needle:
            return True
        if loose and _blog_slug_loose_key(candidate) == loose:
            return True
    return False


def _blog_plain_excerpt(content: Optional[str], limit: int = 240) -> str:
    t = re.sub(r"<[^>]+>", " ", content or "")
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) <= limit:
        return t
    if limit <= 1:
        return t[:limit]
    return t[: limit - 1].rstrip() + "…"


def _cms_plain_excerpt(content: Optional[str], limit: int = 320) -> str:
    """Readable plain text from CMS page body (JSON sections or HTML)."""
    raw = (content or "").strip()
    if not raw:
        return ""
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            chunks: List[str] = []
            hero = data.get("hero")
            if isinstance(hero, dict):
                sub = str(hero.get("subtitle") or "").strip()
                if sub:
                    chunks.append(sub)
            genesis = data.get("genesis")
            if isinstance(genesis, dict):
                for p in genesis.get("paragraphs") or []:
                    t = str(p or "").strip()
                    if t:
                        chunks.append(t)
            for key in ("subtitle", "title"):
                v = data.get(key)
                if isinstance(v, str) and v.strip():
                    chunks.append(v.strip())
            for section_key in ("standard", "fleet", "cta", "workshop", "team", "values"):
                sec = data.get(section_key)
                if isinstance(sec, dict):
                    sub = str(sec.get("subtitle") or "").strip()
                    if sub:
                        chunks.append(sub)
            text = " ".join(chunks).strip()
            if text:
                return _blog_plain_excerpt(text, limit)
    return _blog_plain_excerpt(raw, limit)


def _normalize_footer_blurb(raw: Optional[str], limit: int = 320) -> Optional[str]:
    """Ensure footer/marketing blurbs never expose raw CMS JSON."""
    t = str(raw or "").strip()
    if not t:
        return None
    if t.startswith("{") or t.startswith("["):
        excerpt = _cms_plain_excerpt(t, limit)
        return excerpt or None
    excerpt = _blog_plain_excerpt(t, limit)
    return excerpt or None


def _blog_cover_public_url(raw: Any, request: Request) -> Optional[str]:
    """Sync wrapper — prefer `_blog_cover_public_url_async` in async routes."""
    cr = str(raw or "").strip()
    if not cr:
        return None
    if cr.startswith("http://") or cr.startswith("https://"):
        return cr
    sp = _resolved_blog_cover_storage_path(cr)
    if not sp:
        return None
    base = _infer_public_api_base(request)
    return f"{base}/api/public/blog-asset?path={quote(sp, safe='')}"


async def _blog_cover_public_url_async(raw: Any, request: Request) -> Optional[str]:
    return await _public_list_media_url(request, raw, _resolved_blog_cover_storage_path, "blog-asset")


@api_router.get("/public/branding-asset")
async def public_branding_asset():
    """Serve uploaded company logo without auth (path allowlist: carrental/branding/*). External URLs redirect."""
    doc = await _effective_settings_doc()
    logo = (doc.get("logo_url") or "").strip()
    if not logo:
        raise HTTPException(status_code=404, detail="No logo configured")
    if logo.startswith("http://") or logo.startswith("https://"):
        return RedirectResponse(url=_sanitize_browser_url(logo) or logo, status_code=302)
    path = _resolved_branding_storage_path(logo)
    if not path:
        raise HTTPException(status_code=404, detail="Invalid logo path")
    record = await mysql_file_find_by_path(path)
    data, ct = _fetch_public_asset_bytes(path)
    if not data:
        raise HTTPException(status_code=404, detail="Logo file not found")
    mt = _public_image_media_type(path, record, ct)
    return Response(content=data, media_type=mt)


@api_router.get("/public/team-asset")
async def public_team_asset(path: str = Query(..., min_length=3, max_length=512, description="Storage path under carrental/team/")):
    """Serve team member photos without auth (allowlist: carrental/team/* only)."""
    return await _serve_public_image_asset(
        path,
        _resolved_team_photo_storage_path,
        invalid_detail="Invalid team image path",
        not_found_detail="Team image not found",
    )


@api_router.get("/public/blog-asset")
async def public_blog_asset(path: str = Query(..., min_length=10, max_length=512, description="Storage path under carrental/blogs/")):
    """Serve blog cover images without auth (allowlist: carrental/blogs/* only)."""
    return await _serve_public_image_asset(
        path,
        _resolved_blog_cover_storage_path,
        invalid_detail="Invalid blog image path",
        not_found_detail="Blog image not found",
    )


@api_router.get("/public/testimonial-asset")
async def public_testimonial_asset(
    path: str = Query(..., min_length=10, max_length=512, description="Storage path under carrental/testimonials/"),
):
    """Serve testimonial profile images without auth (allowlist: carrental/testimonials/* only)."""
    return await _serve_public_image_asset(
        path,
        _resolved_testimonial_profile_storage_path,
        invalid_detail="Invalid testimonial image path",
        not_found_detail="Testimonial image not found",
    )


@api_router.get("/public/about-asset")
async def public_about_asset(
    path: str = Query(..., min_length=10, max_length=512, description="Storage path under carrental/about/"),
):
    """Serve about page images without auth (allowlist: carrental/about/* only)."""
    return await _serve_public_image_asset(
        path,
        _resolved_about_image_storage_path,
        invalid_detail="Invalid about image path",
        not_found_detail="About image not found",
    )


@api_router.get("/public/cms-page/{page_key}")
async def get_public_cms_page(page_key: str):
    """
    Public (no auth): published CMS page body for the marketing site / browser.
    Draft or missing pages return published=false without exposing draft HTML.
    """
    key = re.sub(r"[^a-z0-9_-]", "", (page_key or "").lower())[:80]
    if not key:
        raise HTTPException(status_code=400, detail="Invalid page key")
    empty = {
        "key": key,
        "published": False,
        "title": None,
        "content": None,
        "seo_title": None,
        "seo_description": None,
        "updated_at": None,
    }
    try:
        items = await mysql_doc_list("cms_pages", 2000)
    except Exception:
        logger.exception("get_public_cms_page: list cms_pages failed")
        return empty
    match = next((d for d in items if str(d.get("key", "")).strip().lower() == key), None)
    if not match:
        return empty
    if not match.get("is_published"):
        return {**empty, "updated_at": match.get("updated_at")}
    return {
        "key": key,
        "published": True,
        "title": match.get("title"),
        "content": match.get("content"),
        "seo_title": match.get("seo_title"),
        "seo_description": match.get("seo_description"),
        "updated_at": match.get("updated_at"),
    }


async def _list_public_service_cards(limit: int) -> List[Dict[str, Any]]:
    """Shared payload for public service cards (marketing /service page)."""
    try:
        items = await mysql_doc_list("marketing_services", limit)
    except Exception:
        logger.exception("list_public_service_cards: list marketing_services failed")
        return []
    published = [i for i in items if i.get("is_published") is not False]
    published.sort(
        key=lambda x: (int(x.get("display_order") or 0), (str(x.get("title") or "")).lower()),
    )
    out: List[Dict[str, Any]] = []
    for row in published:
        title = (str(row.get("title") or "")).strip()
        body = (str(row.get("body") or "")).strip()
        if not title and not body:
            continue
        out.append(
            {
                "id": row.get("id"),
                "title": title or "Service",
                "body": body,
            }
        )
    return out


@api_router.get("/public/service-cards")
async def get_public_service_cards(limit: int = Query(100, ge=1, le=500)):
    """Public (no auth): published service cards for the marketing /service page (canonical path)."""
    return await _list_public_service_cards(limit)


def default_destinations_cms_sections() -> Dict[str, Any]:
    """Default structured JSON for cms_pages key=destinations (hero slideshow + grid + CTA)."""
    return {
        "version": 1,
        "hero": {
            "eyebrow": "Visit Rwanda",
            "titleLine1": "Explore",
            "titleLine2": "Destinations",
            "subtitle": (
                "Curated tourism packages across Rwanda — gorilla trekking, lake retreats, "
                "safaris, city culture, and rainforest adventures."
            ),
            "primaryButtonText": "View Packages",
            "primaryButtonLink": "#packages",
            "secondaryButtonText": "Plan with Us",
            "secondaryButtonLink": "/contact",
            "images": [],
            "slideshowSeconds": 6,
        },
        "grid": {
            "headingLine1": "Rwanda",
            "headingLine2": "Packages",
            "subtitle": (
                "Curated Rwanda packages from our team — transport, guides, and clear per-person pricing. "
                "Book online or contact us to customize."
            ),
            "subtitleFallback": (
                "Packages are being updated. Contact us to plan your Rwanda trip — gorilla trekking, "
                "safaris, lake retreats, and more."
            ),
        },
        "cta": {
            "title": "Need a Custom Itinerary?",
            "subtitle": "Tell us your dates, group size, and interests — we will build a Rwanda trip around you.",
            "primaryButtonText": "Contact Us",
            "primaryButtonLink": "/contact",
            "secondaryButtonText": "Rent a Vehicle",
            "secondaryButtonLink": "/fleet",
        },
    }


def merge_destinations_cms_sections(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    """Merge saved destinations CMS JSON with defaults (preserves admin edits, backfills new keys)."""
    patch = patch if isinstance(patch, dict) else {}
    base_hero = base.get("hero") if isinstance(base.get("hero"), dict) else {}
    hero_patch = patch.get("hero") if isinstance(patch.get("hero"), dict) else {}
    raw_images = hero_patch.get("images")
    if isinstance(raw_images, list):
        images = [str(p or "").strip() for p in raw_images if str(p or "").strip()]
    else:
        images = base_hero.get("images") if isinstance(base_hero.get("images"), list) else []
    try:
        slideshow_seconds = int(hero_patch.get("slideshowSeconds", base_hero.get("slideshowSeconds", 6)))
    except (TypeError, ValueError):
        slideshow_seconds = 6
    slideshow_seconds = max(3, slideshow_seconds)
    hero = {**base_hero, **hero_patch, "images": images, "slideshowSeconds": slideshow_seconds}
    base_grid = base.get("grid") if isinstance(base.get("grid"), dict) else {}
    grid_patch = patch.get("grid") if isinstance(patch.get("grid"), dict) else {}
    base_cta = base.get("cta") if isinstance(base.get("cta"), dict) else {}
    cta_patch = patch.get("cta") if isinstance(patch.get("cta"), dict) else {}
    return {
        "version": 1,
        "hero": hero,
        "grid": {**base_grid, **grid_patch},
        "cta": {**base_cta, **cta_patch},
    }


def parse_destinations_cms_sections(raw: Optional[str]) -> Dict[str, Any]:
    """Parse cms_pages.content for key=destinations; returns full section schema."""
    base = default_destinations_cms_sections()
    trimmed = str(raw or "").strip()
    if not trimmed or not trimmed.startswith("{"):
        return base
    try:
        parsed = json.loads(trimmed)
    except json.JSONDecodeError:
        return base
    if not isinstance(parsed, dict):
        return base
    return merge_destinations_cms_sections(base, parsed)


def serialize_destinations_cms_sections(sections: Dict[str, Any]) -> str:
    return json.dumps(sections, indent=2)


def _destinations_cms_content_needs_upgrade(raw: Optional[str]) -> bool:
    """True when stored content is empty or missing hero slideshow fields."""
    trimmed = str(raw or "").strip()
    if not trimmed:
        return True
    if not trimmed.startswith("{"):
        return True
    try:
        parsed = json.loads(trimmed)
    except json.JSONDecodeError:
        return True
    if not isinstance(parsed, dict):
        return True
    hero = parsed.get("hero")
    if not isinstance(hero, dict):
        return True
    if not isinstance(hero.get("images"), list):
        return True
    if "slideshowSeconds" not in hero:
        return True
    if not isinstance(parsed.get("grid"), dict) or not isinstance(parsed.get("cta"), dict):
        return True
    merged = parse_destinations_cms_sections(trimmed)
    return serialize_destinations_cms_sections(merged).strip() != trimmed


def _resolved_destination_asset_storage_path(raw: Optional[str]) -> Optional[str]:
    """Normalize destination image path under {APP_NAME}/destinations/ (covers and hero/ slideshow)."""
    return _normalize_app_storage_path(raw, "destinations")


def _resolved_destination_cover_storage_path(raw: Optional[str]) -> Optional[str]:
    """Normalize cover_image to storage key under {APP_NAME}/destinations/."""
    return _resolved_destination_asset_storage_path(raw)


def _parse_destination_highlights(raw: Any) -> List[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    text = str(raw or "").strip()
    if not text:
        return []
    return [ln.strip().lstrip("-• ").strip() for ln in text.splitlines() if ln.strip()]


def _marketing_destination_slug(d: Dict[str, Any]) -> str:
    slug = str(d.get("slug") or "").strip().lower()
    if slug:
        return slug
    title = str(d.get("title") or "").strip().lower()
    if not title:
        return ""
    return re.sub(r"[-\s]+", "-", re.sub(r"[^\w\s-]", "", title).strip("-"))[:80]


async def _find_marketing_destination_by_ref(ref: str) -> Optional[Dict[str, Any]]:
    """Resolve a destination package by primary id or slug (public booking + admin compatibility)."""
    needle = str(ref or "").strip()
    if not needle:
        return None
    dest = await mysql_doc_find_one("marketing_destinations", needle)
    if dest and dest.get("is_published") is not False:
        return dest
    slug_needle = needle.lower()
    try:
        items = await mysql_doc_list("marketing_destinations", 500)
    except Exception:
        logger.exception("_find_marketing_destination_by_ref: list failed")
        return None
    for d in items:
        if d.get("is_published") is False:
            continue
        if str(d.get("id") or "").strip() == needle:
            return d
        if _marketing_destination_slug(d) == slug_needle:
            return d
    return None


async def _serialize_public_destination(d: Dict[str, Any], request: Request) -> Dict[str, Any]:
    img = (d.get("cover_image") or "").strip()
    cover_url = await _public_list_media_url(
        request, img, _resolved_destination_cover_storage_path, "destination-asset"
    )
    try:
        price_amount = float(d.get("price_amount") or 0)
    except (TypeError, ValueError):
        price_amount = 0.0
    try:
        price_amount_max_raw = d.get("price_amount_max")
        price_amount_max = float(price_amount_max_raw) if price_amount_max_raw not in (None, "") else None
    except (TypeError, ValueError):
        price_amount_max = None
    if price_amount_max is not None and price_amount_max <= price_amount:
        price_amount_max = None
    slug = _marketing_destination_slug(d) or "destination"
    video_raw = str(d.get("video_url") or "").strip()
    video_url = None
    if video_raw:
        if video_raw.startswith(("http://", "https://")):
            video_url = _force_https_public_base(video_raw)
        else:
            video_url = await _public_list_media_url(
                request, video_raw, _resolved_destination_asset_storage_path, "destination-asset"
            )
    return {
        "id": d.get("id"),
        "title": d.get("title") or "",
        "slug": slug,
        "description": d.get("description") or "",
        "location": d.get("location") or "",
        "duration": d.get("duration") or "",
        "highlights": _parse_destination_highlights(d.get("highlights")),
        "price_amount": price_amount,
        "price_amount_max": price_amount_max,
        "price_currency": "USD",
        "price_suffix": d.get("price_suffix") or "/person",
        "cover_image_url": cover_url,
        "video_url": video_url,
        "display_order": int(d.get("display_order") or 0),
    }


@api_router.get("/public/destinations")
async def get_public_destinations(request: Request, limit: int = Query(100, ge=1, le=500)):
    """Public (no auth): published Rwanda tourism destination packages."""
    await mysql_ensure_marketing_destinations()
    try:
        items = await mysql_doc_list("marketing_destinations", limit)
    except Exception:
        logger.exception("get_public_destinations: list failed")
        return []
    published = [i for i in items if i.get("is_published") is not False]
    published.sort(key=lambda x: (int(x.get("display_order") or 0), str(x.get("title") or "")))
    out: List[Dict[str, Any]] = []
    for d in published[:limit]:
        out.append(await _serialize_public_destination(d, request))
    return out


@api_router.get("/public/destinations/{slug}")
async def get_public_destination_by_slug(request: Request, slug: str):
    """Public (no auth): single destination package by slug."""
    needle = str(slug or "").strip().lower()
    if not needle:
        raise HTTPException(status_code=404, detail="Not found")
    await mysql_ensure_marketing_destinations()
    dest = await _find_marketing_destination_by_ref(needle)
    if not dest:
        raise HTTPException(status_code=404, detail="Not found")
    return await _serialize_public_destination(dest, request)


@api_router.get("/public/destination-asset")
async def public_destination_asset(
    path: str = Query(..., min_length=10, max_length=512, description="Storage path under carrental/destinations/"),
):
    """Serve destination images without auth (covers and hero slideshow: carrental/destinations/*)."""
    return await _serve_public_image_asset(
        path,
        _resolved_destination_asset_storage_path,
        invalid_detail="Invalid destination image path",
        not_found_detail="Destination image not found",
    )


@api_router.get("/public/marketing-services")
async def get_public_marketing_services(limit: int = Query(100, ge=1, le=500)):
    """Backward-compatible alias for older frontends (same as /public/service-cards)."""
    return await _list_public_service_cards(limit)


@api_router.get("/public/team")
async def get_public_team(request: Request, limit: int = Query(100, ge=1, le=500)):
    """Public (no auth): visible team members for marketing sites (Django client, etc.)."""
    try:
        items = await mysql_doc_list("team_members", limit)
    except Exception:
        logger.exception("get_public_team: list team_members failed")
        return []
    visible = [i for i in items if i.get("is_visible") is not False]
    visible.sort(
        key=lambda x: (int(x.get("display_order") or 0), (str(x.get("full_name") or "")).lower())
    )
    out: List[Dict[str, Any]] = []
    for m in visible:
        ph = (m.get("photo_path") or "").strip()
        if ph.startswith(("http://", "https://")):
            photo_url = ph
        else:
            photo_url = await _public_list_media_url(
                request, ph, _resolved_team_photo_storage_path, "team-asset"
            )
        out.append(
            {
                "full_name": m.get("full_name"),
                "role": m.get("role"),
                "bio": m.get("bio") or "",
                "email": (m.get("email") or "").strip() or None,
                "phone": (m.get("phone") or "").strip() or None,
                "display_order": int(m.get("display_order") or 0),
                "photo_url": photo_url,
            }
        )
    return out


@api_router.get("/public/testimonials")
async def get_public_testimonials(request: Request, limit: int = Query(100, ge=1, le=500)):
    """Public (no auth): visible testimonials for marketing home / landing pages."""
    try:
        items = await mysql_doc_list("testimonials", limit)
    except Exception:
        logger.exception("get_public_testimonials: list testimonials failed")
        return []
    visible = [i for i in items if i.get("is_visible") is not False]
    visible.sort(
        key=lambda x: (int(x.get("display_order") or 0), str(x.get("created_at") or "")),
        reverse=False,
    )
    out: List[Dict[str, Any]] = []
    for t in visible:
        img = (t.get("profile_image") or "").strip()
        if img.startswith(("http://", "https://")):
            profile_image_url = img
        else:
            profile_image_url = await _public_list_media_url(
                request, img, _resolved_testimonial_profile_storage_path, "testimonial-asset"
            )
        try:
            rating = int(t.get("rating") or 5)
        except (TypeError, ValueError):
            rating = 5
        rating = max(1, min(5, rating))
        out.append(
            {
                "id": t.get("id"),
                "name": t.get("name"),
                "testimonial": t.get("testimonial") or "",
                "rating": rating,
                "display_order": int(t.get("display_order") or 0),
                "profile_image_url": profile_image_url,
            }
        )
    return out[:limit]


@api_router.get("/public/blogs")
async def get_public_blogs(request: Request, limit: int = Query(50, ge=1, le=100)):
    """Public (no auth): published blog posts for marketing sites."""
    try:
        items = await mysql_doc_list("blogs", 2000)
    except Exception:
        logger.exception("get_public_blogs: list blogs failed")
        return []
    published = [b for b in items if b.get("is_published") is True]
    published.sort(
        key=lambda x: str(x.get("updated_at") or x.get("created_at") or ""),
        reverse=True,
    )
    out: List[Dict[str, Any]] = []
    for b in published[:limit]:
        out.append(
            {
                "id": b.get("id"),
                "title": b.get("title"),
                "slug": _blog_public_slug(b),
                "category": b.get("category") or "General",
                "tags": b.get("tags") or [],
                "excerpt": _blog_plain_excerpt(b.get("content"), 240),
                "author": b.get("author") or "Editor",
                "cover_image_url": await _blog_cover_public_url_async(b.get("cover_image"), request),
                "created_at": b.get("created_at"),
                "updated_at": b.get("updated_at"),
            }
        )
    return out


@api_router.get("/public/blogs/{slug}")
async def get_public_blog_by_slug(request: Request, slug: str):
    """Public (no auth): one published post by URL slug."""
    key = _blog_slug_key(slug)
    if not key:
        raise HTTPException(status_code=400, detail="Invalid slug")
    try:
        items = await mysql_doc_list("blogs", 2000)
    except Exception:
        logger.exception("get_public_blog_by_slug: list blogs failed")
        raise HTTPException(status_code=503, detail="Blog service unavailable") from None
    match = next(
        (
            d
            for d in items
            if d.get("is_published") is True and _blog_matches_ref(d, slug)
        ),
        None,
    )
    if not match:
        raise HTTPException(status_code=404, detail="Post not found")
    return {
        "id": match.get("id"),
        "title": match.get("title"),
        "slug": _blog_public_slug(match),
        "category": match.get("category") or "General",
        "tags": match.get("tags") or [],
        "content": match.get("content") or "",
        "seo_title": match.get("seo_title"),
        "seo_description": match.get("seo_description"),
        "author": match.get("author") or "Editor",
        "cover_image_url": await _blog_cover_public_url_async(match.get("cover_image"), request),
        "created_at": match.get("created_at"),
        "updated_at": match.get("updated_at"),
    }


# Public vehicle images: allow any safe app slug before /vehicles/ (matches rows in `vehicles.document` JSON).
_VEHICLE_PUBLIC_STORAGE_RE = re.compile(r"^[a-z0-9_-]+/vehicles/.+", re.IGNORECASE)


def _resolved_vehicle_public_storage_path(raw: str) -> Optional[str]:
    """Normalize vehicle image ref to a storage key `{slug}/vehicles/...` (public serve allowlist)."""
    if not raw or ".." in raw:
        return None
    p = str(raw).strip().replace("\\", "/")
    if p.startswith("http://") or p.startswith("https://"):
        if "/api/files/" not in p:
            return None
        try:
            path = urlparse(p).path or ""
        except Exception:
            return None
        if "/api/files/" in path:
            idx = path.index("/api/files/")
            p = path[idx + len("/api/files/") :]
        else:
            return None
    else:
        low = p.lower()
        marker = "api/files/"
        if marker in low:
            idx = low.index(marker)
            p = p[idx + len(marker) :].lstrip("/")
    p = p.lstrip("/")
    if not _VEHICLE_PUBLIC_STORAGE_RE.match(p):
        return None
    return p


def _resolve_single_vehicle_image_url(raw: Any, base: str) -> Optional[str]:
    """Turn stored vehicle image (http URL, /api/files URL, or storage path) into a browser-safe URL."""
    rs = str(raw or "").strip()
    if not rs:
        return None
    if rs.startswith(("http://", "https://")):
        inner = _resolved_vehicle_public_storage_path(rs)
        if inner:
            return _force_https_public_base(f"{base}/api/public/vehicle-asset?path={quote(inner, safe='')}")
        return _force_https_public_base(rs)
    sp = _resolved_vehicle_public_storage_path(rs)
    if not sp:
        return _force_https_public_base(rs) if rs.startswith("http") else None
    return _force_https_public_base(f"{base}/api/public/vehicle-asset?path={quote(sp, safe='')}")


def _coerce_vehicle_image_ref(raw: Any) -> str:
    """Turn a JSON document value (string, dict with url/path, number) into a single ref string."""
    if raw is None:
        return ""
    if isinstance(raw, str):
        t = raw.strip()
        return "" if t == "[object Object]" else t
    if isinstance(raw, bool):
        return ""
    if isinstance(raw, (int, float)):
        t = str(raw).strip()
        return t
    if isinstance(raw, dict):
        o = raw
        for k in (
            "url",
            "href",
            "path",
            "src",
            "file_path",
            "storage_path",
            "image",
            "file",
        ):
            u = o.get(k)
            if u is not None and str(u).strip():
                return str(u).strip()
        return ""
    t = str(raw).strip()
    return "" if not t or t == "[object Object]" else t


def _vehicle_ordered_image_raw_slots(v: Dict[str, Any]) -> List[Tuple[str, str]]:
    """(label, raw_ref) in display order, deduped by raw string.

    Reads the same fields as the admin UI plus common alternates stored only in `vehicles.document` JSON
    (e.g. `images` / `photos` arrays, dict-shaped gallery items, `main_image`, etc.).
    """
    seen_raw: Set[str] = set()
    out: List[Tuple[str, str]] = []

    def add(label: str, raw: Any) -> None:
        s = _coerce_vehicle_image_ref(raw)
        if not s or s in seen_raw:
            return
        seen_raw.add(s)
        out.append((label, s))

    for label, key in (
        ("Hero", "image_url"),
        ("Hero", "main_image"),
        ("Hero", "cover_image"),
        ("Hero", "thumbnail"),
        ("Hero", "photo"),
        ("Front", "image_front"),
        ("Back", "image_back"),
        ("Side", "image_side"),
        ("Interior", "image_interior"),
    ):
        add(label, v.get(key))

    for list_key, label in (
        ("gallery_images", "Gallery"),
        ("images", "Gallery"),
        ("photos", "Gallery"),
        ("media", "Gallery"),
        ("pictures", "Gallery"),
        ("vehicle_images", "Gallery"),
    ):
        raw_list = v.get(list_key)
        if isinstance(raw_list, list):
            for g in raw_list:
                add(label, g)
        elif isinstance(raw_list, dict):
            for g in raw_list.values():
                add(label, g)

    mk = v.get("marketing")
    if isinstance(mk, dict):
        for label, key in (
            ("Hero", "image_url"),
            ("Hero", "hero_image"),
            ("Front", "image_front"),
        ):
            add(label, mk.get(key))
        gl = mk.get("gallery_images") or mk.get("images")
        if isinstance(gl, list):
            for g in gl:
                add("Gallery", g)

    return out


def _public_vehicle_image_slots(v: Dict[str, Any], request: Request) -> List[Dict[str, str]]:
    """Resolved {label, url} for marketing UIs (deduped by final URL)."""
    base = _infer_public_api_base(request)
    seen_url: Set[str] = set()
    slots: List[Dict[str, str]] = []
    for label, raw in _vehicle_ordered_image_raw_slots(v):
        u = _resolve_single_vehicle_image_url(raw, base)
        if not u or u in seen_url:
            continue
        seen_url.add(u)
        slots.append({"label": label, "url": u})
    return slots


def _public_vehicle_browser_image_urls(v: Dict[str, Any], request: Request) -> List[str]:
    return [s["url"] for s in _public_vehicle_image_slots(v, request)]


def _vehicle_str_list(v: Dict[str, Any], key: str) -> List[str]:
    raw = v.get(key)
    if not isinstance(raw, list):
        return []
    return [str(x).strip() for x in raw if str(x).strip()]


def _vehicle_payment_methods(v: Dict[str, Any]) -> List[str]:
    raw = v.get("payment_methods")
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str) and raw.strip():
        return [s.strip() for s in raw.split(",") if s.strip()]
    return []


def _public_vehicle_detail_dict(
    v: Dict[str, Any],
    request: Request,
    branch_display: Optional[str] = None,
) -> Dict[str, Any]:
    """Full public marketing payload for /car-details (excludes registration & internal paths)."""
    st = (v.get("status") or "").strip()
    image_slots = _public_vehicle_image_slots(v, request)
    ordered_imgs = [s["url"] for s in image_slots]
    image_url = ordered_imgs[0] if ordered_imgs else None
    bid = str(v.get("branch_id") or "").strip()

    return {
        "id": v.get("id"),
        "name": v.get("name"),
        "brand": v.get("brand"),
        "model_name": v.get("model_name"),
        "category": v.get("category"),
        "year": v.get("year"),
        "fuel_type": v.get("fuel_type"),
        "transmission": v.get("transmission"),
        "seats": v.get("seats"),
        "doors": v.get("doors"),
        "luggage_capacity": v.get("luggage_capacity"),
        "daily_rate": v.get("daily_rate"),
        "weekly_rate": v.get("weekly_rate"),
        "monthly_rate": v.get("monthly_rate"),
        "hourly_rate": v.get("hourly_rate"),
        "deposit_amount": v.get("deposit_amount"),
        "insurance_cost": v.get("insurance_cost"),
        "driver_fee": v.get("driver_fee"),
        "late_return_fee": v.get("late_return_fee"),
        "airport_pickup_fee": v.get("airport_pickup_fee"),
        "extra_charges": v.get("extra_charges"),
        "discount_rate": v.get("discount_rate"),
        "mileage": v.get("mileage"),
        "mileage_limit_per_day": v.get("mileage_limit_per_day"),
        "status": st,
        "condition": v.get("condition"),
        "features": _vehicle_str_list(v, "features"),
        "comfort_features": _vehicle_str_list(v, "comfort_features"),
        "safety_features": _vehicle_str_list(v, "safety_features"),
        "fuel_policy": v.get("fuel_policy"),
        "cancellation_policy": v.get("cancellation_policy"),
        "smoking_policy": v.get("smoking_policy"),
        "pets_policy": v.get("pets_policy"),
        "cross_border_policy": v.get("cross_border_policy"),
        "min_driver_age": v.get("min_driver_age"),
        "license_requirements": v.get("license_requirements"),
        "international_license_policy": v.get("international_license_policy"),
        "id_requirements": v.get("id_requirements"),
        "payment_methods": _vehicle_payment_methods(v),
        "engine_size": v.get("engine_size"),
        "horsepower": v.get("horsepower"),
        "fuel_consumption": v.get("fuel_consumption"),
        "verified_vehicle": bool(v.get("verified_vehicle")),
        "air_conditioning": bool(v.get("air_conditioning", True)),
        "gps_enabled": bool(v.get("gps_enabled")),
        "bluetooth_usb": bool(v.get("bluetooth_usb")),
        "android_auto_carplay": bool(v.get("android_auto_carplay")),
        "backup_camera": bool(v.get("backup_camera")),
        "parking_sensors": bool(v.get("parking_sensors")),
        "cruise_control": bool(v.get("cruise_control")),
        "heated_seats": bool(v.get("heated_seats")),
        "leather_seats": bool(v.get("leather_seats")),
        "sunroof": bool(v.get("sunroof")),
        "child_seat_support": bool(v.get("child_seat_support")),
        "wifi_available": bool(v.get("wifi_available")),
        "tracking_system": bool(v.get("tracking_system")),
        "abs_brakes": bool(v.get("abs_brakes", True)),
        "airbags": bool(v.get("airbags", True)),
        "stability_control": bool(v.get("stability_control")),
        "lane_assist": bool(v.get("lane_assist")),
        "emergency_braking": bool(v.get("emergency_braking")),
        "tire_pressure_monitoring": bool(v.get("tire_pressure_monitoring")),
        "security_alarm": bool(v.get("security_alarm")),
        "branch_id": bid or None,
        "branch_display": branch_display,
        "image_url": image_url,
        "gallery_images": ordered_imgs,
        "image_slots": image_slots,
        "created_at": v.get("created_at"),
        "updated_at": v.get("updated_at"),
    }


def _public_vehicle_list_item(
    v: Dict[str, Any],
    request: Request,
    bmap: Dict[str, str],
) -> Dict[str, Any]:
    """Map one `vehicles.document` row (+ table timestamps) to the public fleet card payload."""
    st = (v.get("status") or "").strip()
    ordered_imgs = _public_vehicle_browser_image_urls(v, request)
    image_url = ordered_imgs[0] if ordered_imgs else None
    image_slots = _public_vehicle_image_slots(v, request)
    bid = str(v.get("branch_id") or "").strip()
    branch_display = bmap.get(bid) if bid else None
    features = v.get("features") if isinstance(v.get("features"), list) else []
    return {
        "id": v.get("id"),
        "name": v.get("name"),
        "brand": v.get("brand"),
        "model_name": v.get("model_name"),
        "category": v.get("category"),
        "year": v.get("year"),
        "fuel_type": v.get("fuel_type"),
        "transmission": v.get("transmission"),
        "seats": v.get("seats"),
        "doors": v.get("doors"),
        "mileage": v.get("mileage"),
        "air_conditioning": bool(v.get("air_conditioning", True)),
        "daily_rate": v.get("daily_rate"),
        "status": st,
        "condition": v.get("condition"),
        "features": features,
        "image_url": image_url,
        "gallery_images": ordered_imgs,
        "image_slots": image_slots,
        "branch_id": bid or None,
        "branch_display": branch_display,
        "created_at": v.get("created_at"),
        "updated_at": v.get("updated_at"),
    }


@api_router.get("/public/vehicle-asset")
async def public_vehicle_asset(
    path: str = Query(
        ...,
        min_length=8,
        max_length=512,
        description="Storage path like {app}/vehicles/... (must match public allowlist).",
    ),
):
    """Serve vehicle marketing images without auth (allowlist: `{slug}/vehicles/*` storage keys)."""
    storage = _resolved_vehicle_public_storage_path(path)
    if not storage:
        raise HTTPException(status_code=404, detail="Invalid vehicle image path")
    record = await mysql_file_find_by_path(storage)
    data, ct = _fetch_public_asset_bytes(storage)
    if not data:
        raise HTTPException(status_code=404, detail="Vehicle image not found")
    mt = (record.get("content_type") if record else ct) or "application/octet-stream"
    mt = mt.strip() or "application/octet-stream"
    if mt == "application/octet-stream" and "." in storage:
        ext = storage.rsplit(".", 1)[-1].lower()
        mt = {
            "jpg": "image/jpeg",
            "jpeg": "image/jpeg",
            "png": "image/png",
            "webp": "image/webp",
            "gif": "image/gif",
        }.get(ext, mt)
    return Response(content=data, media_type=mt)


def _branch_display_map(br_list: List[Dict[str, Any]]) -> Dict[str, str]:
    """Map branch id → short label for marketing (city – name)."""
    m: Dict[str, str] = {}
    for b in br_list or []:
        bid = str(b.get("id") or "").strip()
        if not bid:
            continue
        c = str(b.get("city") or "").strip()
        n = str(b.get("name") or "").strip()
        if c and n:
            m[bid] = f"{c} – {n}"
        elif n:
            m[bid] = n
        elif c:
            m[bid] = c
    return m


@api_router.get("/public/branches")
async def get_public_branches(limit: int = Query(100, ge=1, le=500)):
    """Public (no auth): office / branch list for marketing pickup locations and contact pages."""
    try:
        items = await mysql_doc_list("branches", limit)
        out: List[Dict[str, Any]] = []
        for b in items:
            out.append(
                {
                    "id": b.get("id"),
                    "name": b.get("name"),
                    "city": b.get("city"),
                    "address": b.get("address"),
                    "manager": b.get("manager"),
                    "phone": (str(b.get("phone") or "").strip() or None),
                    "email": (str(b.get("email") or "").strip() or None),
                    "is_pickup": b.get("is_pickup") is not False,
                    "is_return": b.get("is_return") is not False,
                    "lat": b.get("lat"),
                    "lng": b.get("lng"),
                }
            )
        out.sort(
            key=lambda x: (
                str(x.get("city") or "").lower(),
                str(x.get("name") or "").lower(),
            )
        )
        return out[:limit]
    except Exception:
        logger.exception("get_public_branches: failed")
        return []


@api_router.post("/public/contact", status_code=201)
async def public_contact_submit(payload: ContactMessageIn):
    """Public (no auth): store a marketing-site contact form message for the admin inbox."""
    try:
        doc = payload.model_dump()
        doc["id"] = str(uuid.uuid4())
        doc["name"] = str(doc.get("name") or "").strip()
        doc["email"] = str(doc.get("email") or "").strip().lower()
        doc["subject"] = str(doc.get("subject") or "").strip()
        doc["message"] = str(doc.get("message") or "").strip()
        doc["created_at"] = now_iso()
        doc["updated_at"] = now_iso()
        await mysql_doc_insert("contact_messages", doc)
    except Exception:
        logger.exception("public_contact_submit: insert failed")
        raise HTTPException(
            status_code=500,
            detail="Could not save your message. Please try again later.",
        ) from None
    return {"ok": True, "id": doc["id"]}


@api_router.post("/public/fleet-subscribe", status_code=201)
async def public_fleet_subscribe(payload: FleetSubscribeIn):
    """Public: subscribe email to new-vehicle fleet alerts."""
    email = payload.email.lower().strip()
    if not email:
        raise HTTPException(status_code=400, detail="Email is required.")
    ts = now_iso()
    name = str(payload.name or "").strip()
    try:
        existing_list = await mysql_doc_list("fleet_subscribers", 500, eq_filters={"email": email})
    except Exception:
        logger.exception("fleet_subscribe: lookup failed")
        raise HTTPException(status_code=500, detail="Could not save subscription.") from None

    if existing_list:
        doc = existing_list[0]
        doc["active"] = True
        doc["alerts_vehicles"] = bool(payload.alerts_vehicles)
        if name:
            doc["name"] = name
        if not str(doc.get("unsubscribe_token") or "").strip():
            doc["unsubscribe_token"] = secrets.token_urlsafe(32)
        doc["updated_at"] = ts
        await mysql_doc_update("fleet_subscribers", str(doc["id"]), doc)
        sid = str(doc["id"])
    else:
        sid = str(uuid.uuid4())
        doc = {
            "id": sid,
            "email": email,
            "name": name,
            "active": True,
            "alerts_vehicles": bool(payload.alerts_vehicles),
            "unsubscribe_token": secrets.token_urlsafe(32),
            "created_at": ts,
            "updated_at": ts,
        }
        await mysql_doc_insert("fleet_subscribers", doc)

    return {
        "ok": True,
        "message": "You are subscribed to fleet alerts. We will email you when new vehicles are posted.",
        "id": sid,
    }


@api_router.get("/public/fleet-unsubscribe")
async def public_fleet_unsubscribe(token: str = Query(..., min_length=16, max_length=128)):
    """Public: unsubscribe from fleet alert emails."""
    tok = token.strip()
    try:
        subs = await mysql_doc_list("fleet_subscribers", 5000)
    except Exception:
        raise HTTPException(status_code=500, detail="Could not process unsubscribe.") from None
    match = next((s for s in subs if str(s.get("unsubscribe_token") or "") == tok), None)
    if not match:
        raise HTTPException(status_code=404, detail="Invalid or expired unsubscribe link.")
    match["active"] = False
    match["alerts_vehicles"] = False
    match["updated_at"] = now_iso()
    await mysql_doc_update("fleet_subscribers", str(match["id"]), match)
    return {"ok": True, "message": "You have been unsubscribed from fleet alerts."}


def _xml_esc(text: str) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _sitemap_url_entry(loc: str, *, lastmod: Optional[str] = None, changefreq: str = "weekly", priority: str = "0.7") -> str:
    parts = [f"  <url><loc>{_xml_esc(loc)}</loc>"]
    if lastmod:
        parts.append(f"<lastmod>{_xml_esc(lastmod[:10])}</lastmod>")
    parts.append(f"<changefreq>{changefreq}</changefreq><priority>{priority}</priority></url>")
    return "".join(parts)


@api_router.get("/public/sitemap.xml")
async def public_sitemap_xml():
    """Public XML sitemap for marketing site (static pages, fleet vehicles, blog posts)."""
    base = await _password_reset_frontend_url()
    entries: List[str] = []

    static_routes = [
        ("", "daily", "1.0"),
        ("/fleet", "weekly", "0.9"),
        ("/about", "monthly", "0.8"),
        ("/destinations", "weekly", "0.9"),
        ("/contact", "monthly", "0.7"),
        ("/booking", "weekly", "0.8"),
        ("/reserve", "weekly", "0.85"),
        ("/blog", "weekly", "0.8"),
        ("/terms", "yearly", "0.4"),
    ]
    for path, freq, priority in static_routes:
        loc = f"{base}/" if not path else f"{base}{path}"
        entries.append(_sitemap_url_entry(loc, changefreq=freq, priority=priority))

    try:
        vehicles = await mysql_doc_list("vehicles", 5000)
    except Exception:
        logger.exception("sitemap: list vehicles failed")
        vehicles = []
    for v in vehicles:
        if str(v.get("status") or "").strip() == "out_of_service":
            continue
        vid = str(v.get("id") or "").strip()
        if not vid:
            continue
        lastmod = str(v.get("updated_at") or v.get("created_at") or "")[:10] or None
        entries.append(
            _sitemap_url_entry(
                f"{base}/car-details/{vid}",
                lastmod=lastmod,
                changefreq="weekly",
                priority="0.6",
            )
        )

    try:
        blogs = await mysql_doc_list("blogs", 2000)
    except Exception:
        logger.exception("sitemap: list blogs failed")
        blogs = []
    for b in blogs:
        if b.get("is_published") is not True:
            continue
        slug = _blog_public_slug(b)
        if not slug:
            continue
        lastmod = str(b.get("updated_at") or b.get("created_at") or "")[:10] or None
        entries.append(
            _sitemap_url_entry(
                f"{base}/blog/{slug}",
                lastmod=lastmod,
                changefreq="monthly",
                priority="0.5",
            )
        )

    try:
        await mysql_ensure_marketing_destinations()
        destinations = await mysql_doc_list("marketing_destinations", 500)
    except Exception:
        logger.exception("sitemap: list destinations failed")
        destinations = []
    for d in destinations:
        if d.get("is_published") is False:
            continue
        slug = str(d.get("slug") or "").strip()
        if not slug:
            continue
        lastmod = str(d.get("updated_at") or d.get("created_at") or "")[:10] or None
        entries.append(
            _sitemap_url_entry(
                f"{base}/destinations/{slug}",
                lastmod=lastmod,
                changefreq="weekly",
                priority="0.75",
            )
        )

    body = "\n".join(entries)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{body}\n"
        "</urlset>"
    )
    return Response(content=xml, media_type="application/xml")


def _parse_public_booking_calendar_date(raw: str) -> date:
    t = (raw or "").strip()
    if not t:
        raise ValueError("empty date")
    if "T" in t:
        t = t.split("T", 1)[0]
    t = t[:10]
    return datetime.strptime(t, "%Y-%m-%d").date()


async def _public_find_or_create_customer_id(full_name: str, email: str, phone: str) -> str:
    em = email.strip().lower()
    rows = await mysql_doc_list("customers", 5000)
    for c in rows:
        if str(c.get("email") or "").strip().lower() == em:
            return str(c.get("id") or "")
    cid = str(uuid.uuid4())
    ts = now_iso()
    doc: Dict[str, Any] = {
        "id": cid,
        "full_name": full_name.strip(),
        "email": em,
        "phone": phone.strip(),
        "license_number": None,
        "address": None,
        "city": None,
        "country": None,
        "emergency_contact": None,
        "is_blacklisted": False,
        "loyalty_points": 0,
        "wallet_balance": 0.0,
        "created_at": ts,
        "updated_at": ts,
    }
    await mysql_doc_insert("customers", doc)
    return cid


@api_router.post("/public/bookings", status_code=201)
async def public_create_booking(payload: PublicBookingIn):
    """Public (no auth): create a pending booking from marketing vehicle detail. Total = inclusive calendar days × daily rate."""
    v = await mysql_doc_find_one("vehicles", str(payload.vehicle_id).strip())
    if not v:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    st = (v.get("status") or "").strip()
    if st == "out_of_service":
        raise HTTPException(status_code=404, detail="Vehicle not available")

    try:
        d_pick = _parse_public_booking_calendar_date(payload.pickup_date)
        d_ret = _parse_public_booking_calendar_date(payload.return_date)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid pickup_date or return_date (use YYYY-MM-DD).",
        ) from None

    if d_ret < d_pick:
        raise HTTPException(
            status_code=400,
            detail="Return date must be on or after pickup date.",
        )

    # Inclusive calendar days (pickup and return dates both count).
    rental_days = max(1, (d_ret - d_pick).days + 1)

    daily = float(v.get("daily_rate") or 0)
    if daily <= 0:
        raise HTTPException(
            status_code=400,
            detail="This vehicle has no valid daily rate; contact us to book.",
        )

    total_amount = round(daily * float(rental_days), 2)

    br_list: List[Dict[str, Any]] = []
    try:
        br_list = await mysql_doc_list("branches", 500)
    except Exception:
        logger.exception("public_create_booking: branches list failed")
    bmap = _branch_display_map(br_list)

    pid = str(payload.pickup_branch_id or "").strip() or None
    rid = str(payload.return_branch_id or "").strip() or None
    if payload.return_same:
        rid = pid
    pickup_label = bmap.get(pid, "") if pid else ""
    return_label = bmap.get(rid, "") if rid else ""
    if pid and not pickup_label:
        pickup_label = f"Branch {pid}"
    if rid and not return_label:
        return_label = f"Branch {rid}"
    if not pickup_label:
        pickup_label = (v.get("name") or "Vehicle").strip() or "Pickup TBD"
    if not return_label:
        return_label = pickup_label

    try:
        cid = await _public_find_or_create_customer_id(
            payload.guest_full_name,
            str(payload.guest_email),
            payload.guest_phone,
        )
    except Exception:
        logger.exception("public_create_booking: customer create/find failed")
        raise HTTPException(
            status_code=500,
            detail="Could not save customer details. Please try again.",
        ) from None

    bid = str(uuid.uuid4())
    ts = now_iso()
    p_iso = d_pick.isoformat()
    r_iso = d_ret.isoformat()
    notes = (payload.notes or "").strip()
    booking: Dict[str, Any] = {
        "id": bid,
        "customer_id": cid,
        "vehicle_id": str(v.get("id")),
        "driver_id": None,
        "pickup_date": p_iso,
        "return_date": r_iso,
        "pickup_location": pickup_label,
        "return_location": return_label,
        "total_amount": total_amount,
        "status": "pending",
        "payment_status": "pending",
        "notes": notes,
        "source": "public_marketing",
        "rental_days": rental_days,
        "daily_rate_snapshot": daily,
        "pickup_branch_id": pid,
        "return_branch_id": rid,
        "vehicle_name_snapshot": (v.get("name") or "").strip()
        or " ".join(
            [str(v.get("brand") or "").strip(), str(v.get("model_name") or "").strip()]
        ).strip(),
        "guest_email_snapshot": str(payload.guest_email).strip().lower(),
        "guest_name_snapshot": (payload.guest_full_name or "").strip(),
        "guest_phone_snapshot": (payload.guest_phone or "").strip(),
        "created_at": ts,
        "updated_at": ts,
    }
    try:
        await mysql_doc_insert("bookings", booking)
    except Exception:
        logger.exception("public_create_booking: insert booking failed")
        raise HTTPException(
            status_code=500,
            detail="Could not save booking. Please try again later.",
        ) from None

    return {
        "id": bid,
        "status": "pending",
        "rental_days": rental_days,
        "total_amount": total_amount,
        "daily_rate": daily,
        "pickup_date": p_iso,
        "return_date": r_iso,
        "vehicle_id": str(v.get("id")),
        "customer_id": cid,
    }


@api_router.post("/public/destination-bookings", status_code=201)
async def public_create_destination_booking(payload: PublicDestinationBookingIn):
    """Public (no auth): book a Rwanda tourism destination package."""
    await mysql_ensure_marketing_destinations()
    dest = await _find_marketing_destination_by_ref(str(payload.destination_id).strip())
    if not dest:
        raise HTTPException(status_code=404, detail="Destination package not found")

    try:
        travel = _parse_public_booking_calendar_date(payload.travel_date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid travel_date (use YYYY-MM-DD).") from None

    try:
        price = float(dest.get("price_amount") or 0)
    except (TypeError, ValueError):
        price = 0.0
    if price <= 0:
        raise HTTPException(
            status_code=400,
            detail="This package has no valid price; contact us to book.",
        )

    party = int(payload.party_size)
    total_amount = round(price * float(party), 2)

    try:
        cid = await _public_find_or_create_customer_id(
            payload.guest_full_name,
            str(payload.guest_email),
            payload.guest_phone,
        )
    except Exception:
        logger.exception("public_create_destination_booking: customer create/find failed")
        raise HTTPException(status_code=500, detail="Could not save guest details.") from None

    bid = str(uuid.uuid4())
    ts = now_iso()
    travel_iso = travel.isoformat()
    notes = (payload.notes or "").strip()
    dest_title = str(dest.get("title") or "Destination package").strip()
    booking_doc: Dict[str, Any] = {
        "id": bid,
        "destination_id": str(dest.get("id")),
        "destination_title_snapshot": dest_title,
        "destination_slug_snapshot": str(dest.get("slug") or "").strip(),
        "customer_id": cid,
        "travel_date": travel_iso,
        "party_size": party,
        "total_amount": total_amount,
        "price_snapshot": price,
        "price_currency_snapshot": dest.get("price_currency") or "USD",
        "price_suffix_snapshot": dest.get("price_suffix") or "/person",
        "status": "pending",
        "payment_status": "pending",
        "notes": notes,
        "source": "public_marketing_destination",
        "guest_email_snapshot": str(payload.guest_email).strip().lower(),
        "guest_name_snapshot": (payload.guest_full_name or "").strip(),
        "guest_phone_snapshot": (payload.guest_phone or "").strip(),
        "created_at": ts,
        "updated_at": ts,
    }
    try:
        await mysql_doc_insert("destination_bookings", booking_doc)
    except Exception:
        logger.exception("public_create_destination_booking: insert failed")
        raise HTTPException(status_code=500, detail="Could not save booking.") from None

    return {
        "id": bid,
        "status": "pending",
        "total_amount": total_amount,
        "travel_date": travel_iso,
        "party_size": party,
        "destination_id": str(dest.get("id")),
        "destination_title": dest_title,
        "customer_id": cid,
    }


@api_router.get("/public/vehicles")
async def get_public_vehicles(
    request: Request,
    limit: int = Query(60, ge=1, le=200),
    status: Optional[str] = Query(
        None,
        description="Filter by status (e.g. available). Omit to return all non–out_of_service.",
    ),
):
    """Public (no auth): fleet for marketing sites — no registration numbers or internal-only paths."""
    try:
        items = await mysql_doc_list("vehicles", 2000)
    except Exception:
        logger.exception("get_public_vehicles: list failed")
        return []
    try:
        br_items = await mysql_doc_list("branches", 500)
    except Exception:
        logger.exception("get_public_vehicles: list branches failed")
        br_items = []
    bmap = _branch_display_map(br_items)
    skip = {"out_of_service"}
    out: List[Dict[str, Any]] = []
    for v in items:
        st = (v.get("status") or "").strip()
        if st in skip:
            continue
        if status and st != status.strip():
            continue
        out.append(_public_vehicle_list_item(v, request, bmap))
        if len(out) >= limit:
            break
    return out


@api_router.get("/public/vehicles/{vehicle_id}")
async def get_public_vehicle_detail(request: Request, vehicle_id: str):
    """Public (no auth): one vehicle for marketing detail pages — excludes registration and internal paths."""
    try:
        v = await mysql_doc_find_one("vehicles", vehicle_id)
    except Exception:
        logger.exception("get_public_vehicle_detail: find failed")
        raise HTTPException(status_code=500, detail="Could not load vehicle")
    if not v:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    st = (v.get("status") or "").strip()
    if st == "out_of_service":
        raise HTTPException(status_code=404, detail="Vehicle not found")

    bid = str(v.get("branch_id") or "").strip()
    branch_display = None
    if bid:
        try:
            br_items = await mysql_doc_list("branches", 500)
            branch_display = _branch_display_map(br_items).get(bid)
        except Exception:
            logger.exception("get_public_vehicle_detail: branches failed")

    return _public_vehicle_detail_dict(v, request, branch_display)


@api_router.get("/settings")
async def get_settings(user=Depends(get_current_user)):
    s = await mysql_settings_get()
    if not s:
        default = {**_settings_default_dict(), "updated_at": now_iso()}
        await mysql_settings_upsert(default)
        default.pop("_id", None)
        return default
    merged = {**_settings_default_dict(), **s}
    merged.pop("_id", None)
    merged["currency"] = "USD"
    if merged.get("logo_url"):
        merged["logo_url"] = _sanitize_browser_url(merged["logo_url"])
    if merged.get("website_url"):
        merged["website_url"] = _sanitize_browser_url(merged["website_url"])
    return merged

@api_router.put("/settings")
async def update_settings(payload: SettingsIn, user=Depends(get_current_user)):
    existing = await mysql_settings_get() or {}
    incoming = payload.model_dump()
    if not str(incoming.get("smtp_password") or "").strip():
        incoming["smtp_password"] = existing.get("smtp_password")
    if incoming.get("logo_url"):
        incoming["logo_url"] = _sanitize_browser_url(incoming["logo_url"])
    if incoming.get("website_url"):
        incoming["website_url"] = _sanitize_browser_url(incoming["website_url"])
    doc = {**_settings_default_dict(), **existing, **incoming, "currency": "USD"}
    doc["id"] = "global"
    doc["updated_at"] = now_iso()
    await mysql_settings_upsert(doc)
    await log_activity(user["email"], "update_settings")
    doc.pop("_id", None)
    return doc

@api_router.get("/users")
async def list_users(user=Depends(get_current_user)):
    return await mysql_users_list(500)

# ---------- Reports ----------
@api_router.get("/reports/financial")
async def financial_report(user=Depends(get_current_user)):
    payments = await mysql_doc_list("payments", 5000)
    total_in = sum(p["amount"] for p in payments if p.get("type") == "payment" and p.get("status") == "completed")
    total_refunds = sum(p["amount"] for p in payments if p.get("type") == "refund")
    deposits = sum(p["amount"] for p in payments if p.get("type") == "deposit")
    return {
        "total_revenue": round(total_in, 2),
        "total_refunds": round(total_refunds, 2),
        "deposits": round(deposits, 2),
        "net": round(total_in - total_refunds, 2),
        "tax_estimate": round(total_in * 0.18, 2),
    }

@api_router.get("/reports/operational")
async def operational_report(user=Depends(get_current_user)):
    bookings = await mysql_doc_list("bookings", 5000)
    vehicles = await mysql_doc_list("vehicles", 2000)
    return {
        "total_bookings": len(bookings),
        "vehicle_utilization_pct": round((sum(1 for v in vehicles if v.get("status") == "rented") / max(len(vehicles), 1)) * 100, 2),
        "avg_booking_value": round(sum(b.get("total_amount", 0) for b in bookings) / max(len(bookings), 1), 2),
    }

# ---------- Exports (CSV / Excel / PDF) ----------
# openpyxl → numpy on some installs; reportlab is heavy. Lazy-import inside handlers so
# Passenger/shared hosts without AVX2-compatible numpy wheels can still boot the API.

EXPORTABLE = {
    "vehicles": ["name", "brand", "category", "registration_number", "year", "fuel_type", "transmission", "daily_rate", "status", "mileage"],
    "bookings": [
        "id",
        "customer_id",
        "guest_name_snapshot",
        "guest_email_snapshot",
        "guest_phone_snapshot",
        "vehicle_id",
        "pickup_date",
        "return_date",
        "total_amount",
        "status",
        "payment_status",
    ],
    "customers": ["full_name", "email", "phone", "license_number", "city", "country", "loyalty_points", "wallet_balance", "is_blacklisted"],
    "drivers": ["full_name", "phone", "email", "license_number", "is_available", "salary", "rating", "trips_completed"],
    "payments": ["reference", "booking_id", "amount", "method", "type", "status", "created_at"],
    "maintenance": ["vehicle_id", "type", "description", "cost", "scheduled_date", "status", "garage"],
    "promotions": ["code", "description", "discount_percent", "valid_from", "valid_until", "is_active", "used_count", "usage_limit"],
    "reviews": ["customer_id", "vehicle_id", "rating", "comment", "is_approved"],
    "branches": ["name", "city", "address", "manager", "phone", "email"],
    "team_members": ["full_name", "role", "email", "phone", "display_order", "is_visible", "photo_path"],
    "testimonials": ["name", "testimonial", "rating", "display_order", "is_visible", "profile_image"],
    "marketing_services": ["title", "body", "display_order", "is_published"],
    "marketing_destinations": [
        "title",
        "slug",
        "description",
        "location",
        "duration",
        "highlights",
        "price_amount",
        "price_amount_max",
        "price_currency",
        "price_suffix",
        "cover_image",
        "display_order",
        "is_published",
    ],
    "destination_bookings": [
        "destination_id",
        "travel_date",
        "party_size",
        "total_amount",
        "status",
        "guest_name_snapshot",
        "guest_email_snapshot",
        "guest_phone_snapshot",
    ],
    "tickets": ["subject", "customer_email", "priority", "status", "created_at"],
}

@api_router.get("/exports/{resource}.{fmt}")
async def export_resource(resource: str, fmt: str, user=Depends(get_current_user)):
    if resource not in EXPORTABLE:
        raise HTTPException(status_code=400, detail=f"Resource '{resource}' is not exportable")
    if fmt not in ("csv", "xlsx", "pdf"):
        raise HTTPException(status_code=400, detail="Format must be csv, xlsx, or pdf")

    company_name = (await _effective_settings_doc()).get("company_name") or "NovaCar Admin"

    cols = EXPORTABLE[resource]
    items = await mysql_doc_list(resource, 5000)
    rows = [[str(i.get(c, ""))[:200] for c in cols] for i in items]

    filename = f"{resource}_export_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"

    if fmt == "csv":
        buf = io.StringIO()
        writer = _csv.writer(buf)
        writer.writerow([c.replace("_", " ").upper() for c in cols])
        writer.writerows(rows)
        await log_activity(user["email"], f"export_{resource}_csv")
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}.csv"'},
        )

    if fmt == "xlsx":
        try:
            from openpyxl import Workbook
        except Exception as e:
            raise HTTPException(
                status_code=503,
                detail="Excel export unavailable on this server (openpyxl/numpy). Use CSV export, or reinstall numpy for your CPU (see hosting docs).",
            ) from e
        wb = Workbook()
        ws = wb.active
        ws.title = resource[:31]
        ws.append([c.replace("_", " ").upper() for c in cols])
        for row in rows:
            ws.append(row)
        for i, _ in enumerate(cols, 1):
            ws.column_dimensions[chr(64 + i)].width = 18
        out = io.BytesIO()
        wb.save(out)
        out.seek(0)
        await log_activity(user["email"], f"export_{resource}_xlsx")
        return StreamingResponse(
            iter([out.getvalue()]),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}.xlsx"'},
        )

    # PDF (lazy import — keeps cold start light)
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.lib import colors as rl_colors
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet
    except Exception as e:
        raise HTTPException(
            status_code=503,
            detail="PDF export unavailable (reportlab failed to load). Use CSV instead.",
        ) from e
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=letter, leftMargin=24, rightMargin=24, topMargin=32, bottomMargin=24)
    styles = getSampleStyleSheet()
    story = [
        Paragraph(f"<b>{company_name} — {resource.replace('_', ' ').title()} Report</b>", styles["Title"]),
        Paragraph(f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} · {len(items)} records", styles["Normal"]),
        Spacer(1, 12),
    ]
    table_data = [[c.replace("_", " ").upper() for c in cols]] + rows
    tbl = Table(table_data, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), rl_colors.HexColor("#E60000")),
        ("TEXTCOLOR", (0, 0), (-1, 0), rl_colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 8),
        ("GRID", (0, 0), (-1, -1), 0.25, rl_colors.HexColor("#CCCCCC")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [rl_colors.white, rl_colors.HexColor("#FAFAFA")]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(tbl)
    doc.build(story)
    out.seek(0)
    await log_activity(user["email"], f"export_{resource}_pdf")
    return StreamingResponse(
        iter([out.getvalue()]),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}.pdf"'},
    )

# ---------- AI Smart Features ----------
try:
    from emergentintegrations.llm.chat import LlmChat, UserMessage
except ImportError:
    LlmChat = None  # type: ignore[misc, assignment]
    UserMessage = None  # type: ignore[misc, assignment]

EMERGENT_LLM_KEY = os.environ.get("EMERGENT_LLM_KEY", "")

class AIRecommendIn(BaseModel):
    customer_id: Optional[str] = None
    preferences: Optional[str] = None  # free-text "I need an SUV for 5 days, family trip"

@api_router.post("/ai/recommend")
async def ai_recommend(payload: AIRecommendIn, user=Depends(get_current_user)):
    if LlmChat is None or UserMessage is None:
        raise HTTPException(
            status_code=503,
            detail="AI features require the proprietary emergentintegrations package (not published on PyPI).",
        )
    if not EMERGENT_LLM_KEY:
        raise HTTPException(status_code=503, detail="LLM key not configured")
    vehicles = await mysql_doc_list("vehicles", 50, status="available")
    veh_text = "\n".join([f"- {v['name']} | {v.get('category')} | seats {v.get('seats')} | {v.get('fuel_type')} | ${v.get('daily_rate')}/day | {v.get('transmission')}" for v in vehicles[:25]])
    customer_ctx = ""
    if payload.customer_id:
        c = await mysql_doc_find_one("customers", payload.customer_id)
        if c:
            past = await mysql_doc_list("bookings", 20, eq_filters={"customer_id": payload.customer_id})
            customer_ctx = f"Customer: {c.get('full_name')}, loyalty {c.get('loyalty_points')} pts, past bookings: {len(past)}"

    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id=f"recommend-{payload.customer_id or 'guest'}",
        system_message="You are a car rental concierge. Recommend the top 3 vehicles from the provided fleet that best match the customer needs. Reply in concise plain text with: 1) Top pick (name + 1 sentence reason), 2) Alternative (name + 1 sentence reason), 3) Budget option (name + 1 sentence reason). No markdown, no greeting."
    ).with_model("anthropic", "claude-sonnet-4-5-20250929")

    msg = UserMessage(text=f"AVAILABLE FLEET:\n{veh_text}\n\n{customer_ctx}\n\nCUSTOMER PREFERENCES: {payload.preferences or 'No specific preferences provided'}")
    try:
        response = await chat.send_message(msg)
        await log_activity(user["email"], "ai_recommend")
        return {"recommendation": response, "available_count": len(vehicles)}
    except Exception as e:
        logger.exception("ai_recommend failed")
        raise HTTPException(status_code=500, detail=f"AI request failed: {str(e)}")

@api_router.post("/ai/dynamic-pricing")
async def ai_dynamic_pricing(user=Depends(get_current_user)):
    if LlmChat is None or UserMessage is None:
        raise HTTPException(
            status_code=503,
            detail="AI features require the proprietary emergentintegrations package (not published on PyPI).",
        )
    if not EMERGENT_LLM_KEY:
        raise HTTPException(status_code=503, detail="LLM key not configured")
    vehicles = await mysql_doc_list("vehicles", 50)
    bookings = await mysql_doc_list("bookings", 500)

    veh_summary = []
    for v in vehicles[:15]:
        veh_bookings = sum(1 for b in bookings if b.get("vehicle_id") == v["id"])
        veh_summary.append(f"- {v['name']} | category {v.get('category')} | base ${v.get('daily_rate')}/day | status {v.get('status')} | bookings: {veh_bookings}")

    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id="pricing-advisor",
        system_message="You are a revenue management AI for a car rental company. Analyze the fleet utilization and recommend dynamic price adjustments. Output ONLY a plain-text list with format: 'Vehicle Name → suggested multiplier (e.g., 1.15x or 0.90x) → 1-line reason'. Cover top 5 highest-impact recommendations."
    ).with_model("anthropic", "claude-sonnet-4-5-20250929")

    msg = UserMessage(text=f"FLEET UTILIZATION DATA:\n{chr(10).join(veh_summary)}\n\nTotal bookings: {len(bookings)}\nCurrent month: {datetime.now(timezone.utc).strftime('%B %Y')}")
    try:
        response = await chat.send_message(msg)
        await log_activity(user["email"], "ai_dynamic_pricing")
        return {"suggestions": response, "vehicles_analyzed": len(vehicles)}
    except Exception as e:
        logger.exception("ai_dynamic_pricing failed")
        raise HTTPException(status_code=500, detail=f"AI request failed: {str(e)}")

@api_router.post("/ai/demand-prediction")
async def ai_demand_prediction(user=Depends(get_current_user)):
    if LlmChat is None or UserMessage is None:
        raise HTTPException(
            status_code=503,
            detail="AI features require the proprietary emergentintegrations package (not published on PyPI).",
        )
    if not EMERGENT_LLM_KEY:
        raise HTTPException(status_code=503, detail="LLM key not configured")
    bookings = await mysql_doc_list("bookings", 1000)
    vehicles = await mysql_doc_list("vehicles", 100)

    # Build category breakdown
    cat_counts: Dict[str, int] = {}
    for b in bookings:
        v = next((x for x in vehicles if x["id"] == b.get("vehicle_id")), None)
        if v:
            cat = v.get("category", "Other")
            cat_counts[cat] = cat_counts.get(cat, 0) + 1
    breakdown = "\n".join([f"- {k}: {v} bookings" for k, v in cat_counts.items()])

    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id="demand-predictor",
        system_message="You are a demand forecasting AI for a car rental business. Provide a brief forecast (4-6 short sentences) covering: expected demand trend next 30 days, top categories to stock up, any oversupply risks. Plain text only."
    ).with_model("anthropic", "claude-sonnet-4-5-20250929")

    msg = UserMessage(text=f"HISTORICAL BOOKINGS BY CATEGORY:\n{breakdown}\n\nTotal fleet: {len(vehicles)} vehicles\nTotal bookings: {len(bookings)}\nCurrent month: {datetime.now(timezone.utc).strftime('%B %Y')}")
    try:
        response = await chat.send_message(msg)
        await log_activity(user["email"], "ai_demand_prediction")
        return {"forecast": response}
    except Exception as e:
        logger.exception("ai_demand_prediction failed")
        raise HTTPException(status_code=500, detail=f"AI request failed: {str(e)}")

# ---------- CMS defaults (terms + service for admin / public API) ----------

def _default_vehicle_doors(category: Optional[str], seats: Optional[int]) -> int:
    cat = (category or "").strip().lower()
    if "sport" in cat:
        return 2
    if seats is not None and int(seats) >= 7:
        return 5
    if "suv" in cat:
        return 5
    return 4


def _infer_vehicle_air_conditioning(v: Dict[str, Any]) -> bool:
    raw = v.get("air_conditioning")
    if raw is not None:
        return bool(raw)
    features = v.get("features") if isinstance(v.get("features"), list) else []
    feat_text = " ".join(str(f).lower() for f in features)
    if any(token in feat_text for token in ("ac", "a/c", "air conditioning", "air-conditioning")):
        return True
    return True


async def mysql_repair_vehicle_fleet_specs() -> None:
    """Backfill doors and air_conditioning on vehicles missing those fields (idempotent)."""
    try:
        items = await mysql_doc_list("vehicles", 2000)
    except Exception:
        logger.exception("mysql_repair_vehicle_fleet_specs: list failed")
        return
    for v in items:
        vid = str(v.get("id") or "").strip()
        if not vid:
            continue
        patch: Dict[str, Any] = {}
        if v.get("doors") is None:
            seats = v.get("seats")
            try:
                seats_int = int(seats) if seats is not None else None
            except (TypeError, ValueError):
                seats_int = None
            patch["doors"] = _default_vehicle_doors(v.get("category"), seats_int)
        if v.get("air_conditioning") is None:
            patch["air_conditioning"] = _infer_vehicle_air_conditioning(v)
        if not patch:
            continue
        patch["updated_at"] = now_iso()
        merged = {**v, **patch}
        try:
            await mysql_doc_update("vehicles", vid, merged)
            logger.info("mysql_repair_vehicle_fleet_specs: patched %s keys=%s", vid, list(patch.keys()))
        except Exception:
            logger.exception("mysql_repair_vehicle_fleet_specs: update %s failed", vid)


async def mysql_ensure_default_cms_pages() -> None:
    """
    Ensure `terms` and `service` rows exist for the admin CMS editors and GET /api/public/cms-page/{key}.
    Idempotent: skips keys already present. If only legacy key `services` exists, clones it to `service`.
    """
    try:
        items = await mysql_doc_list("cms_pages", 2000)
    except Exception:
        logger.exception("mysql_ensure_default_cms_pages: list cms_pages failed")
        return

    def _by_key(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for d in rows:
            k = str(d.get("key", "")).strip().lower()
            if k:
                out[k] = d
        return out

    by_key = _by_key(items)
    legacy = by_key.get("services")
    if legacy and "service" not in by_key:
        doc = {
            "id": str(uuid.uuid4()),
            "key": "service",
            "title": (str(legacy.get("title") or "").strip() or "Our Services"),
            "content": legacy.get("content") or "",
            "seo_title": legacy.get("seo_title"),
            "seo_description": legacy.get("seo_description"),
            "is_published": bool(legacy.get("is_published", True)),
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
        try:
            await mysql_doc_insert("cms_pages", doc)
            logger.info("mysql_ensure_default_cms_pages: added cms_pages key=service from legacy key=services")
        except Exception:
            logger.exception("mysql_ensure_default_cms_pages: clone services→service failed")
        try:
            items = await mysql_doc_list("cms_pages", 2000)
            by_key = _by_key(items)
        except Exception:
            logger.exception("mysql_ensure_default_cms_pages: re-list after clone failed")
            return

    templates: Dict[str, Dict[str, Any]] = {
        "terms": {
            "key": "terms",
            "title": "Terms & Conditions",
            "content": (
                "<h1>Terms &amp; Conditions</h1>"
                "<p>Edit this page in the admin under <strong>Marketing → Terms page</strong>. "
                "The marketing site can read it from <code>/api/public/cms-page/terms</code>.</p>"
            ),
            "seo_title": None,
            "seo_description": None,
            "is_published": True,
        },
        "service": {
            "key": "service",
            "title": "Our Services",
            "content": (
                "<h1>Our Services</h1>"
                "<p>Edit this page under <strong>Marketing → Services page</strong>. "
                "The marketing site can read it from <code>/api/public/cms-page/service</code>.</p>"
            ),
            "seo_title": None,
            "seo_description": None,
            "is_published": True,
        },
        "destinations": {
            "key": "destinations",
            "title": "Visit Rwanda",
            "content": serialize_destinations_cms_sections(default_destinations_cms_sections()),
            "seo_title": "Rwanda Tourism Destinations — Safari, Lakes & City Tours",
            "seo_description": "Explore Rwanda with curated destination packages: gorilla trekking, Lake Kivu, Akagera safari, Kigali city tours, and more.",
            "is_published": True,
        },
        "fleet": {
            "key": "fleet",
            "title": "Our Fleet",
            "content": "",
            "seo_title": None,
            "seo_description": None,
            "is_published": False,
        },
        "blog": {
            "key": "blog",
            "title": "Blog",
            "content": "",
            "seo_title": None,
            "seo_description": None,
            "is_published": False,
        },
    }
    for key, body in templates.items():
        if key in by_key:
            continue
        doc = {**body, "id": str(uuid.uuid4()), "created_at": now_iso(), "updated_at": now_iso()}
        try:
            await mysql_doc_insert("cms_pages", doc)
            logger.info("mysql_ensure_default_cms_pages: inserted default cms_pages key=%s", key)
        except Exception:
            logger.exception("mysql_ensure_default_cms_pages: insert key=%s failed", key)


def default_marketing_destinations_seed() -> List[Dict[str, Any]]:
    """Default Rwanda tourism packages for marketing_destinations (admin + public API)."""
    return [
        {
            "title": "Volcanoes National Park — Gorilla Trek",
            "slug": "volcanoes-gorilla-trek",
            "description": "Track mountain gorillas in the misty Virunga volcanoes with expert guides, park permits coordination, and comfortable transport from Kigali.",
            "location": "Volcanoes National Park, Musanze",
            "duration": "2 days / 1 night",
            "highlights": "Gorilla trekking permit coordination\nExpert local guide\nRound-trip transport from Kigali\nOvernight near the park",
            "price_amount": 1800,
            "price_currency": "USD",
            "price_suffix": "/person",
            "cover_image": None,
            "display_order": 0,
            "is_published": True,
        },
        {
            "title": "Lake Kivu — Gisenyi Weekend",
            "slug": "lake-kivu-gisenyi",
            "description": "Relax on Rwanda's largest lake with boat trips, lakeside dining, and scenic drives along the Congo Nile Trail.",
            "location": "Gisenyi / Rubavu, Western Province",
            "duration": "3 days / 2 nights",
            "highlights": "Lakeside resort stay\nSunset boat cruise\nCongo Nile Trail viewpoints\nFresh tilapia dining experience",
            "price_amount": 450,
            "price_currency": "USD",
            "price_suffix": "/person",
            "cover_image": None,
            "display_order": 1,
            "is_published": True,
        },
        {
            "title": "Akagera National Park Safari",
            "slug": "akagera-safari",
            "description": "Big-five style wildlife safari in eastern Rwanda — elephants, giraffes, zebras, and lakeside game drives.",
            "location": "Akagera National Park, Eastern Province",
            "duration": "2 days / 1 night",
            "highlights": "Game drives with ranger\nPark entry coordination\nLodge or camp accommodation\nPhotography-friendly vehicle",
            "price_amount": 520,
            "price_currency": "USD",
            "price_suffix": "/person",
            "cover_image": None,
            "display_order": 2,
            "is_published": True,
        },
        {
            "title": "Kigali City & Culture Tour",
            "slug": "kigali-city-tour",
            "description": "Discover Kigali's art, history, and coffee culture — genocide memorial, local markets, and craft cooperatives.",
            "location": "Kigali City",
            "duration": "1 day",
            "highlights": "Kigali Genocide Memorial visit\nKimironko market experience\nLocal coffee tasting\nCraft cooperative stop",
            "price_amount": 95,
            "price_currency": "USD",
            "price_suffix": "/person",
            "cover_image": None,
            "display_order": 3,
            "is_published": True,
        },
        {
            "title": "Nyungwe Forest Canopy Walk",
            "slug": "nyungwe-canopy",
            "description": "Walk among ancient rainforest treetops, spot colobus monkeys, and hike to stunning waterfalls in southern Rwanda.",
            "location": "Nyungwe National Park",
            "duration": "2 days / 1 night",
            "highlights": "Canopy walkway experience\nPrimate tracking options\nWaterfall hike\nForest lodge stay",
            "price_amount": 380,
            "price_currency": "USD",
            "price_suffix": "/person",
            "cover_image": None,
            "display_order": 4,
            "is_published": True,
        },
    ]


async def mysql_ensure_marketing_destinations() -> None:
    """
    Ensure marketing_destinations has default published packages when none are available.
    Idempotent: production DBs that already have vehicles skip seed_demo_data but still need packages.
    Also backfills defaults when rows exist but none are published (common after partial migrations).
    """
    try:
        items = await mysql_doc_list("marketing_destinations", 500)
    except Exception:
        logger.exception("mysql_ensure_marketing_destinations: list failed")
        return
    existing_slugs = {_marketing_destination_slug(d) for d in items if _marketing_destination_slug(d)}
    if any(d.get("is_published") is not False for d in items):
        return
    destinations_seed = default_marketing_destinations_seed()
    ts = now_iso()
    to_insert: List[Dict[str, Any]] = []
    for d in destinations_seed:
        slug = _marketing_destination_slug(d)
        if slug and slug in existing_slugs:
            continue
        doc = {**d, "id": str(uuid.uuid4()), "created_at": ts, "updated_at": ts}
        to_insert.append(doc)
    if not to_insert:
        return
    try:
        await mysql_doc_insert_many("marketing_destinations", to_insert)
        logger.info("mysql_ensure_marketing_destinations: inserted %s default packages", len(to_insert))
    except Exception:
        logger.exception("mysql_ensure_marketing_destinations: insert failed")


async def mysql_upgrade_destinations_cms_sections() -> None:
    """
    Backfill cms_pages key=destinations with structured JSON (hero images + slideshowSeconds).
    Idempotent: only updates when content is empty or missing slideshow schema fields.
    """
    try:
        items = await mysql_doc_list("cms_pages", 2000)
    except Exception:
        logger.exception("mysql_upgrade_destinations_cms_sections: list cms_pages failed")
        return

    match = next((d for d in items if str(d.get("key", "")).strip().lower() == "destinations"), None)
    if not match or not match.get("id"):
        return

    raw = str(match.get("content") or "")
    if not _destinations_cms_content_needs_upgrade(raw):
        return

    merged = parse_destinations_cms_sections(raw)
    new_content = serialize_destinations_cms_sections(merged)
    doc = {
        **match,
        "content": new_content,
        "title": (str(match.get("title") or "").strip() or "Visit Rwanda"),
        "seo_title": match.get("seo_title") or "Rwanda Tourism Destinations — Safari, Lakes & City Tours",
        "seo_description": match.get("seo_description")
        or "Explore Rwanda with curated destination packages: gorilla trekking, Lake Kivu, Akagera safari, Kigali city tours, and more.",
        "updated_at": now_iso(),
    }
    try:
        await mysql_doc_update("cms_pages", str(match["id"]), doc)
        logger.info("mysql_upgrade_destinations_cms_sections: upgraded destinations CMS hero slideshow schema")
    except Exception:
        logger.exception("mysql_upgrade_destinations_cms_sections: update failed")


# ---------- Seed ----------
async def seed_admin():
    admin_email = os.environ.get("ADMIN_EMAIL", "admin@carrental.com").lower()
    admin_password = os.environ.get("ADMIN_PASSWORD", "Admin@123")
    existing = await mysql_user_find_by_email(admin_email, exclude_password=False)
    if not existing:
        await mysql_user_insert({
            "id": str(uuid.uuid4()),
            "email": admin_email,
            "name": "Super Admin",
            "phone": None,
            "avatar_url": None,
            "password_hash": hash_password(admin_password),
            "role": "super_admin",
            "created_at": now_iso(),
        })
        logger.info(f"Seeded admin: {admin_email}")
    else:
        if not verify_password(admin_password, existing["password_hash"]):
            await mysql_user_update_password(admin_email, hash_password(admin_password))

async def seed_demo_data():
    if await mysql_doc_count("vehicles") > 0:
        return
    logger.info("Seeding demo data...")

    # Branches
    branches = [
        {"name": "Downtown Hub", "city": "New York", "address": "120 Park Ave", "manager": "James Carter", "phone": "+1-212-555-0101", "email": "ny@eliteride.com", "is_pickup": True, "is_return": True, "lat": 40.7549, "lng": -73.9840},
        {"name": "Airport Branch", "city": "Los Angeles", "address": "1 World Way, LAX", "manager": "Sarah Lin", "phone": "+1-310-555-0188", "email": "lax@eliteride.com", "is_pickup": True, "is_return": True, "lat": 33.9416, "lng": -118.4085},
        {"name": "Beach Office", "city": "Miami", "address": "1500 Ocean Drive", "manager": "Carlos Vega", "phone": "+1-305-555-0142", "email": "mia@eliteride.com", "is_pickup": True, "is_return": True, "lat": 25.7825, "lng": -80.1340},
    ]
    branch_ids = []
    for b in branches:
        b["id"] = str(uuid.uuid4())
        b["created_at"] = now_iso()
        b["updated_at"] = now_iso()
        branch_ids.append(b["id"])
    await mysql_doc_insert_many("branches", branches)

    # Vehicles
    vehicle_data = [
        ("Tesla Model S", "Tesla", "Model S Plaid", "Luxury", "NY-2024-001", 2024, "Electric", "Automatic", 5, 220, "available", 8500, "https://images.unsplash.com/photo-1755880107456-8becf9a985bb?w=600"),
        ("Range Rover Sport", "Land Rover", "Sport HSE", "SUV", "LA-2023-014", 2023, "Petrol", "Automatic", 7, 180, "rented", 12400, "https://images.unsplash.com/photo-1763443536611-6fa59a9a4ed9?w=600"),
        ("Toyota Camry", "Toyota", "Camry XSE", "Sedan", "MIA-2024-007", 2024, "Hybrid", "Automatic", 5, 75, "available", 5200, None),
        ("BMW X5", "BMW", "X5 xDrive40i", "SUV", "NY-2023-022", 2023, "Petrol", "Automatic", 7, 150, "available", 9100, None),
        ("Mercedes E-Class", "Mercedes", "E350", "Luxury", "LA-2024-031", 2024, "Petrol", "Automatic", 5, 165, "maintenance", 6800, None),
        ("Honda Civic", "Honda", "Civic Touring", "Sedan", "MIA-2023-019", 2023, "Petrol", "Automatic", 5, 55, "available", 14200, None),
        ("Ford Mustang GT", "Ford", "Mustang GT", "Sports", "NY-2024-008", 2024, "Petrol", "Manual", 4, 140, "rented", 3400, None),
        ("Audi Q7", "Audi", "Q7 Premium", "SUV", "LA-2023-027", 2023, "Petrol", "Automatic", 7, 175, "available", 11500, None),
        ("Jeep Wrangler", "Jeep", "Wrangler Rubicon", "SUV", "MIA-2024-012", 2024, "Petrol", "Automatic", 4, 120, "out_of_service", 7800, None),
        ("Hyundai Elantra", "Hyundai", "Elantra SEL", "Sedan", "NY-2024-018", 2024, "Petrol", "Automatic", 5, 50, "available", 2900, None),
        ("Porsche 911", "Porsche", "911 Carrera", "Sports", "LA-2024-002", 2024, "Petrol", "Automatic", 4, 350, "reserved", 1800, None),
        ("Chevrolet Tahoe", "Chevrolet", "Tahoe LT", "SUV", "MIA-2023-033", 2023, "Petrol", "Automatic", 8, 130, "available", 10200, None),
    ]
    vehicles = []
    for name, brand, model_name, cat, reg, yr, fuel, trans, seats, rate, status, mile, img in vehicle_data:
        vehicles.append({
            "id": str(uuid.uuid4()),
            "name": name, "brand": brand, "model_name": model_name, "category": cat,
            "registration_number": reg, "year": yr, "fuel_type": fuel, "transmission": trans,
            "seats": seats,
            "doors": 2 if cat == "Sports" else (5 if cat == "SUV" or seats >= 7 else 4),
            "air_conditioning": True,
            "daily_rate": rate, "discount_rate": None, "status": status,
            "mileage": mile, "image_url": img,
            "insurance_expiry": (datetime.now(timezone.utc) + timedelta(days=180)).isoformat(),
            "branch_id": branch_ids[hash(reg) % 3],
            "features": ["GPS", "Bluetooth", "AC", "Sunroof"] if cat != "Sedan" else ["Bluetooth", "AC"],
            "condition": "Excellent", "gps_enabled": True,
            "created_at": now_iso(), "updated_at": now_iso(),
        })
    await mysql_doc_insert_many("vehicles", vehicles)

    # Customers
    customer_data = [
        ("Emily Johnson", "emily.j@example.com", "+1-555-0101", "DL-NY-9821", "USA"),
        ("Michael Chen", "m.chen@example.com", "+1-555-0102", "DL-CA-4412", "USA"),
        ("Olivia Martinez", "olivia.m@example.com", "+1-555-0103", "DL-FL-7733", "USA"),
        ("Daniel Smith", "d.smith@example.com", "+1-555-0104", "DL-NY-2256", "USA"),
        ("Ava Williams", "ava.w@example.com", "+1-555-0105", "DL-CA-9087", "USA"),
        ("Liam Garcia", "liam.g@example.com", "+1-555-0106", "DL-FL-1199", "USA"),
        ("Sophia Brown", "sophia.b@example.com", "+1-555-0107", "DL-NY-3344", "USA"),
        ("Noah Davis", "noah.d@example.com", "+1-555-0108", "DL-CA-5678", "USA"),
    ]
    customers = []
    for name, email, phone, dl, country in customer_data:
        customers.append({
            "id": str(uuid.uuid4()),
            "full_name": name, "email": email, "phone": phone, "license_number": dl,
            "address": "123 Demo Street", "city": "New York", "country": country,
            "emergency_contact": "+1-555-9999", "is_blacklisted": False,
            "loyalty_points": (hash(email) % 500) + 50, "wallet_balance": float((hash(email) % 200)),
            "created_at": now_iso(), "updated_at": now_iso(),
        })
    await mysql_doc_insert_many("customers", customers)

    # Drivers
    drivers = []
    for n in ["Robert King", "Patricia Lee", "Henry Wright", "Linda Scott", "Patrick O'Brien"]:
        drivers.append({
            "id": str(uuid.uuid4()),
            "full_name": n, "phone": f"+1-555-0{(hash(n) % 900):03d}",
            "email": f"{n.split()[0].lower()}@eliteride.com",
            "license_number": f"DR-{hash(n) % 99999}",
            "is_available": (hash(n) % 2 == 0),
            "salary": 3500.0, "rating": round(4 + (hash(n) % 100) / 100, 1),
            "trips_completed": hash(n) % 200, "branch_id": branch_ids[hash(n) % 3],
            "created_at": now_iso(), "updated_at": now_iso(),
        })
    await mysql_doc_insert_many("drivers", drivers)

    # Bookings + Payments (last 6 months)
    bookings = []
    payments = []
    statuses = ["pending", "confirmed", "ongoing", "completed", "completed", "completed", "cancelled"]
    for i in range(40):
        v = vehicles[i % len(vehicles)]
        c = customers[i % len(customers)]
        st = statuses[i % len(statuses)]
        days = (i % 7) + 1
        amount = v["daily_rate"] * days
        booked_days_ago = (i * 5) % 180
        ts = (datetime.now(timezone.utc) - timedelta(days=booked_days_ago)).isoformat()
        bookings.append({
            "id": str(uuid.uuid4()),
            "customer_id": c["id"], "vehicle_id": v["id"], "driver_id": None,
            "pickup_date": ts, "return_date": ts,
            "pickup_location": "Downtown Hub", "return_location": "Downtown Hub",
            "total_amount": amount, "status": st, "payment_status": "paid" if st == "completed" else "pending",
            "notes": "", "created_at": ts, "updated_at": ts,
        })
        if st == "completed":
            payments.append({
                "id": str(uuid.uuid4()),
                "booking_id": bookings[-1]["id"], "customer_id": c["id"],
                "amount": amount, "method": ["card", "cash", "bank_transfer", "mobile_money"][i % 4],
                "type": "payment", "status": "completed",
                "reference": f"TX-{1000 + i}",
                "created_at": ts, "updated_at": ts,
            })
    await mysql_doc_insert_many("bookings", bookings)
    if payments:
        await mysql_doc_insert_many("payments", payments)

    # Reviews
    reviews = []
    for i, c in enumerate(customers[:5]):
        reviews.append({
            "id": str(uuid.uuid4()),
            "customer_id": c["id"], "vehicle_id": vehicles[i]["id"],
            "rating": [5, 4, 5, 3, 4][i], "comment": ["Outstanding!", "Great car, smooth ride.", "Loved the experience.", "Decent value.", "Will rent again."][i],
            "is_approved": i != 3, "is_hidden": False,
            "created_at": now_iso(), "updated_at": now_iso(),
        })
    await mysql_doc_insert_many("reviews", reviews)

    # Promotions
    promos = [
        {"code": "SUMMER25", "description": "25% off summer rentals", "discount_percent": 25, "discount_amount": 0,
        "valid_from": now_iso(), "valid_until": (datetime.now(timezone.utc) + timedelta(days=60)).isoformat(),
        "is_active": True, "usage_limit": 200, "used_count": 47},
        {"code": "WELCOME10", "description": "First-time customer 10% off", "discount_percent": 10, "discount_amount": 0,
        "valid_from": now_iso(), "valid_until": (datetime.now(timezone.utc) + timedelta(days=365)).isoformat(),
        "is_active": True, "usage_limit": 1000, "used_count": 312},
    ]
    for p in promos:
        p["id"] = str(uuid.uuid4()); p["created_at"] = now_iso(); p["updated_at"] = now_iso()
    await mysql_doc_insert_many("promotions", promos)

    # Maintenance
    maint = []
    for i, v in enumerate(vehicles[:5]):
        maint.append({
            "id": str(uuid.uuid4()),
            "vehicle_id": v["id"],
            "type": ["oil_change", "tire", "repair", "inspection", "oil_change"][i],
            "description": ["Routine oil change", "Front tire replacement", "Brake pad repair", "Annual inspection", "Oil & filter"][i],
            "cost": [80, 320, 450, 120, 90][i],
            "scheduled_date": (datetime.now(timezone.utc) + timedelta(days=i * 7)).isoformat(),
            "completed_date": None,
            "status": ["scheduled", "in_progress", "completed", "scheduled", "scheduled"][i],
            "garage": "EliteRide Garage",
            "created_at": now_iso(), "updated_at": now_iso(),
        })
    await mysql_doc_insert_many("maintenance", maint)

    # Tickets
    tickets = [
        {"subject": "Late return penalty inquiry", "customer_email": "emily.j@example.com", "description": "I returned the car 30 minutes late and was charged...", "priority": "medium", "status": "open"},
        {"subject": "Refund request for cancelled booking", "customer_email": "m.chen@example.com", "description": "Booking #4421 was cancelled due to weather.", "priority": "high", "status": "in_progress"},
        {"subject": "Damaged seat reported", "customer_email": "olivia.m@example.com", "description": "Found a scratch on the rear seat after pickup.", "priority": "low", "status": "resolved"},
    ]
    for t in tickets:
        t["id"] = str(uuid.uuid4()); t["created_at"] = now_iso(); t["updated_at"] = now_iso()
    await mysql_doc_insert_many("tickets", tickets)

    # Notifications
    notes = [
        {"type": "booking", "title": "New booking request", "message": "Emily Johnson booked Tesla Model S", "channel": "in_app", "is_read": False},
        {"type": "payment", "title": "Payment received", "message": "$650 received from Michael Chen", "channel": "in_app", "is_read": False},
        {"type": "maintenance", "title": "Oil change due", "message": "Range Rover Sport needs oil change in 3 days", "channel": "in_app", "is_read": True},
        {"type": "system", "title": "Insurance expiring soon", "message": "BMW X5 insurance expires in 14 days", "channel": "in_app", "is_read": False},
    ]
    for n in notes:
        n["id"] = str(uuid.uuid4()); n["created_at"] = now_iso(); n["updated_at"] = now_iso()
    await mysql_doc_insert_many("notifications", notes)

    # Blogs
    blogs = [
        {"title": "Top 10 Road Trips in the USA", "slug": "top-10-road-trips-usa", "category": "Travel",
        "tags": ["roadtrip", "usa", "travel"], "content": "Discover stunning routes...",
        "seo_title": "Top 10 USA Road Trips", "seo_description": "Best road trips to take in the USA",
        "cover_image": None, "is_published": True, "author": "Admin"},
        {"title": "How to Choose the Right Rental Car", "slug": "choose-rental-car", "category": "Guides",
        "tags": ["rental", "guide"], "content": "When choosing a rental car, consider...",
        "seo_title": "Rental Car Buying Guide", "seo_description": "Complete guide for choosing the right rental car",
        "cover_image": None, "is_published": True, "author": "Admin"},
    ]
    for b in blogs:
        b["id"] = str(uuid.uuid4()); b["created_at"] = now_iso(); b["updated_at"] = now_iso()
    await mysql_doc_insert_many("blogs", blogs)

    # Testimonials (marketing quotes — optional seed)
    testimonials_seed = [
        {
            "name": "Sarah M.",
            "testimonial": "Seamless pickup in Kigali and a spotless SUV for our volcano trip. Highly recommend.",
            "profile_image": None,
            "rating": 5,
            "display_order": 0,
            "is_visible": True,
        },
        {
            "name": "James O.",
            "testimonial": "Fair pricing, clear insurance options, and the team answered WhatsApp within minutes.",
            "profile_image": None,
            "rating": 5,
            "display_order": 1,
            "is_visible": True,
        },
        {
            "name": "Aline K.",
            "testimonial": "Great airport transfer and a comfortable car for a week of meetings. Will book again.",
            "profile_image": None,
            "rating": 4,
            "display_order": 2,
            "is_visible": True,
        },
    ]
    for t in testimonials_seed:
        t["id"] = str(uuid.uuid4())
        t["created_at"] = now_iso()
        t["updated_at"] = now_iso()
    await mysql_doc_insert_many("testimonials", testimonials_seed)

    destinations_seed = default_marketing_destinations_seed()
    for d in destinations_seed:
        d["id"] = str(uuid.uuid4())
        d["created_at"] = now_iso()
        d["updated_at"] = now_iso()
    await mysql_doc_insert_many("marketing_destinations", destinations_seed)

    # CMS Pages
    destinations_cms_content = serialize_destinations_cms_sections(default_destinations_cms_sections())
    cms = [
        {"key": "about", "title": "About EliteRide", "content": "EliteRide is a premium car rental service...", "is_published": True},
        {"key": "service", "title": "Our Services", "content": "We offer luxury sedans, SUVs, sports cars...", "is_published": True},
        {
            "key": "destinations",
            "title": "Visit Rwanda",
            "content": destinations_cms_content,
            "seo_title": "Rwanda Tourism Destinations — Safari, Lakes & City Tours",
            "seo_description": "Explore Rwanda with curated destination packages: gorilla trekking, Lake Kivu, Akagera safari, Kigali city tours, and more.",
            "is_published": True,
        },
        {"key": "contact", "title": "Contact Us", "content": "Reach us at hello@eliteride.com", "is_published": True},
        {"key": "faq", "title": "Frequently Asked Questions", "content": "Q: What documents do I need? A: A valid driver's license...", "is_published": True},
        {"key": "privacy", "title": "Privacy Policy", "content": "We respect your privacy...", "is_published": True},
        {"key": "terms", "title": "Terms & Conditions", "content": "By using EliteRide, you agree...", "is_published": True},
    ]
    for c in cms:
        c["id"] = str(uuid.uuid4()); c["seo_title"] = None; c["seo_description"] = None
        c["created_at"] = now_iso(); c["updated_at"] = now_iso()
    await mysql_doc_insert_many("cms_pages", cms)

    logger.info("Demo data seeded.")

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize DB/storage; do not crash the WSGI worker if MySQL is misconfigured on hosting."""
    global _startup_db_ready, _startup_error
    _startup_db_ready = False
    _startup_error = None
    try:
        _validate_mysql_env()
        await mysql_init_schema()
        await mysql_repair_all_document_tables()
        await seed_admin()
        await seed_demo_data()
        await mysql_repair_vehicle_fleet_specs()
        await mysql_ensure_default_cms_pages()
        await mysql_ensure_marketing_destinations()
        await mysql_upgrade_destinations_cms_sections()
        _startup_db_ready = True
    except PyMySQLOperationalError:
        _startup_error = (
            "MySQL connection failed. Set MYSQL_HOST, MYSQL_PORT, MYSQL_USER, MYSQL_PASSWORD, DB_NAME. "
            "On cPanel use MYSQL_UNIX_SOCKET=/var/lib/mysql/mysql.sock (or path from cPanel) "
            "or MYSQL_USE_LOCALHOST_SOCKET=1."
        )
        logger.exception(_startup_error)
    except RuntimeError as exc:
        _startup_error = str(exc)
        logger.exception("Startup configuration error")
    except Exception:
        _startup_error = "Database startup failed during schema or seed"
        logger.exception(_startup_error)
    try:
        init_storage()
    except Exception:
        logger.exception("Storage init failed (file uploads may be unavailable)")
    yield
    try:
        await mysql_close()
    except Exception:
        pass

app = FastAPI(title="Car Rental Super Admin API", lifespan=lifespan)

# Register CORS before mounting routes so preflight (OPTIONS) and all /api responses get ACAO headers.
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    max_age=86400,
    **_cors_middleware_kwargs(),
)
# Last registered runs first on incoming requests.
app.add_middleware(ProxySchemeMiddleware)
app.add_middleware(ForceHttpsMiddleware)
app.add_middleware(EnsureCORSMiddleware)


def _server_listen_config() -> Dict[str, Any]:
    host = (os.environ.get("HOST") or os.environ.get("BIND", "") or "0.0.0.0").strip()
    port = int(os.environ.get("PORT", "8000"))
    return {"host": host, "port": port}


def _local_ipv4_candidates() -> List[str]:
    """Best-effort LAN / routable IPv4s for this machine (no extra packages)."""
    seen: set = set()
    ordered: List[str] = []
    # Typical default-route interface (works when outbound UDP is allowed)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.25)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and ip not in seen:
            seen.add(ip)
            ordered.append(ip)
    except OSError:
        pass
    try:
        hn = socket.gethostname()
        for info in socket.getaddrinfo(hn, None, socket.AF_INET, socket.SOCK_STREAM):
            addr = info[4][0]
            if addr.startswith("127."):
                continue
            if addr not in seen:
                seen.add(addr)
                ordered.append(addr)
    except OSError:
        pass
    loop = "127.0.0.1"
    if loop not in seen:
        ordered.append(loop)
    return ordered


@app.get("/health", include_in_schema=False)
@app.get("/api/health", include_in_schema=False)
async def health_check():
    """Lightweight probe for load balancers / hosting panels (no DB required)."""
    return {
        "status": "ok" if _startup_db_ready else "degraded",
        "database": _startup_db_ready,
        "error": _startup_error,
        "service": "Car Rental Super Admin API",
    }


@app.get("/", include_in_schema=False)
async def root(request: Request):
    """Running server info: bind address, detected IPs, and entry URLs (API under /api)."""
    try:
        listen = _server_listen_config()
        port = listen["port"]
        ips = _local_ipv4_candidates()
        base_urls: List[str] = []
        for ip in ips:
            u = f"http://{ip}:{port}/"
            if u not in base_urls:
                base_urls.append(u)
        try:
            this_url = str(request.base_url).rstrip("/") + "/"
        except Exception:
            this_url = None
        forwarded = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").strip()
        public_base = None
        if forwarded:
            host = forwarded.split(",")[0].strip()
            on_production = any(s in host.lower() for s in _PRODUCTION_HTTPS_HOST_SUFFIXES)
            scheme = (request.headers.get("x-forwarded-proto") or request.url.scheme or ("https" if on_production else "http")).split(",")[0].strip()
            if on_production:
                scheme = "https"
            public_base = _force_https_public_base(f"{scheme}://{host}/")

        return {
            "service": "Car Rental Super Admin API",
            "status": "running" if _startup_db_ready else "degraded",
            "database": "connected" if _startup_db_ready else "unavailable",
            "startup_error": _startup_error,
            "listen": listen,
            "ip_addresses": ips,
            "urls": {"home": base_urls, "local_only": f"http://127.0.0.1:{port}/"},
            "this_request": {"base_url": this_url, "as_seen_publicly": public_base},
            "health": "/health",
            "openapi": "/openapi.json",
            "docs": "/docs",
            "redoc": "/redoc",
            "api": "/api",
        }
    except Exception:
        logger.exception("root handler failed")
        return {
            "service": "Car Rental Super Admin API",
            "status": "degraded" if not _startup_db_ready else "running",
            "database": "connected" if _startup_db_ready else "unavailable",
            "startup_error": _startup_error,
            "api": "/api",
            "health": "/health",
        }


@app.get("/favicon.ico", include_in_schema=False)
async def favicon_placeholder():
    """Avoid 404 noise when browsers request a favicon from the API origin."""
    return _favicon_response()


@app.get("/.well-known/appspecific/com.chrome.devtools.json", include_in_schema=False)
async def chrome_devtools_wellknown():
    """Chrome DevTools probes this path; harmless empty reply."""
    return Response(content=b"{}", media_type="application/json")


# ---------- Mount ----------
app.include_router(api_router)

# ---------- WSGI (LiteSpeed Passenger / cPanel — see passenger_wsgi.py) ----------
# Never point Passenger at bare `app` (ASGI). Use `application` / passenger_wsgi.py only.
def _wsgi_install_a2wsgi_help(environ, start_response):
    """Used when importing this module exposes `application` but a2wsgi is absent."""
    return _missing_a2wsgi_wsgi_handler(environ, start_response)


try:
    from a2wsgi import ASGIMiddleware

    asgi_app = app  # ASGI — use with uvicorn only (server:asgi_app)
    application = _wrap_wsgi_favicon(ASGIMiddleware(asgi_app))
    wsgi = application  # alias: some hosting docs use `wsgi`
    wsgi_application = application  # alias: Django-style name seen in some panels
    # cPanel often sets startup file server.py + entry point `app` — must be WSGI, not FastAPI.
    app = application
except ImportError:  # pragma: no cover
    logger.error(
        "a2wsgi is not installed — WSGI/Passenger cannot run this API. pip install a2wsgi"
    )
    asgi_app = app
    application = _wrap_wsgi_favicon(_wsgi_install_a2wsgi_help)
    wsgi = application
    wsgi_application = application
    app = application

if __name__ == "__main__":
    import uvicorn

    host = (os.environ.get("HOST") or os.environ.get("BIND", "") or "0.0.0.0").strip()
    port = int(os.environ.get("PORT", "8000"))
    logger.info("Starting API at http://%s:%s (API routes under /api)", host, port)
    uvicorn.run("server:asgi_app", host=host, port=port)
