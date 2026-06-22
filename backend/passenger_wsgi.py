"""
LiteSpeed Passenger / cPanel Python entry for backend.canvastoursafrica.com

Panel settings (Setup Python App):
  Application root:  /home/canvetav/backend  (your deploy folder)
  Startup file:      passenger_wsgi.py
  Entry point:       application

WRONG (causes TypeError: FastAPI.__call__() missing 'send'):
  Startup file server.py + entry point app  BEFORE this fix
  or entry point server:app / importing bare FastAPI

After deploy, restart the app and check stderr for:
  [passenger_wsgi] WSGI entry loaded OK
"""
import base64
import os
import sys
import traceback
from typing import Optional

PROJECT_HOME = os.path.dirname(os.path.abspath(__file__))
if PROJECT_HOME not in sys.path:
    sys.path.insert(0, PROJECT_HOME)

# Favicon at WSGI boundary — never touches FastAPI/a2wsgi (avoids 500 on /favicon.ico).
_FAVICON_ICO_BYTES = base64.b64decode(
    "AAABAAEAEBAAAAEAIABoBAAAFgAAACgAAAAQAAAAIAAAAAEAIAAAAAAAQAQAAAAAAAAAAAAAAAAAAAAAAAAAAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AADm/wAA5v8AAOb/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=="
)


_PRODUCTION_HTTPS_HOST_SUFFIXES = ("canvastoursafrica.com", "novacarrentals.com")


def _wsgi_path(environ) -> str:
    return (environ.get("PATH_INFO") or environ.get("REDIRECT_URL") or "").split("?")[0] or "/"


def _request_host(environ) -> str:
    return (
        environ.get("HTTP_X_FORWARDED_HOST")
        or environ.get("HTTP_HOST")
        or environ.get("SERVER_NAME")
        or ""
    ).split(",")[0].strip().lower()


def _is_production_host(host: str) -> bool:
    return bool(host) and any(s in host for s in _PRODUCTION_HTTPS_HOST_SUFFIXES)


def _is_tls_client(environ) -> bool:
    """True when the browser connected over HTTPS (via LiteSpeed / cPanel proxy)."""
    if str(environ.get("HTTPS", "")).lower() in ("1", "on", "true", "yes"):
        return True
    xf = (environ.get("HTTP_X_FORWARDED_PROTO") or "").split(",")[0].strip().lower()
    if xf == "https":
        return True
    if str(environ.get("HTTP_X_FORWARDED_SSL", "")).lower() in ("1", "on"):
        return True
    try:
        if int(environ.get("SERVER_PORT", "80") or "80") == 443:
            return True
    except ValueError:
        pass
    return False


def _normalize_proxy_environ(environ):
    """Fix scheme for ASGI when TLS terminates at LiteSpeed (prevents http:// in API URLs)."""
    host = _request_host(environ)
    if _is_production_host(host):
        environ["wsgi.url_scheme"] = "https"
        if (environ.get("HTTP_X_FORWARDED_PROTO") or "").split(",")[0].strip().lower() != "https":
            environ["HTTP_X_FORWARDED_PROTO"] = "https"
    return environ


def _https_redirect(environ, start_response):
    """Redirect http://production-host → https:// (fixes mixed-content / chrome frame errors)."""
    host = _request_host(environ)
    if not _is_production_host(host) or _is_tls_client(environ):
        return None
    path = (environ.get("SCRIPT_NAME") or "") + (environ.get("PATH_INFO") or "/")
    qs = environ.get("QUERY_STRING") or ""
    hostname = host.split(":")[0]
    location = f"https://{hostname}{path}"
    if qs:
        location += "?" + qs
    start_response(
        "301 Moved Permanently",
        [
            ("Location", location),
            ("Content-Type", "text/plain; charset=utf-8"),
            ("Content-Length", "0"),
            ("Cache-Control", "no-cache"),
        ],
    )
    return []


def _favicon_wsgi(environ, start_response):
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


def _is_fastapi_asgi(obj) -> bool:
    """Detect accidental WSGI use of the bare FastAPI instance."""
    cls = type(obj).__name__
    mod = getattr(type(obj), "__module__", "")
    return cls == "FastAPI" and "fastapi" in mod


try:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(PROJECT_HOME, ".env"))
except ImportError:
    pass

print("[passenger_wsgi] module loaded (server.py loads on first API request)", file=sys.stderr, flush=True)

_inner_wsgi = None
_server_import_error: Optional[str] = None


def _load_server_wsgi():
    """Lazy import — keeps Passenger worker boot fast; surfaces import errors as 500 not 503."""
    global _inner_wsgi, _server_import_error
    if _inner_wsgi is not None:
        return _inner_wsgi
    if _server_import_error is not None:
        raise RuntimeError(_server_import_error)
    try:
        from server import application as loaded

        if _is_fastapi_asgi(loaded):
            raise RuntimeError(
                "server.application is still FastAPI (ASGI). "
                "Install a2wsgi in this venv: pip install 'a2wsgi==1.10.10'"
            )
        _inner_wsgi = loaded
        print("[passenger_wsgi] server.py loaded OK", file=sys.stderr, flush=True)
        return _inner_wsgi
    except Exception:
        _server_import_error = traceback.format_exc()
        raise RuntimeError(_server_import_error) from None


def _wsgi_boot_health(environ, start_response):
    """Always-available health probe — proves Passenger reached passenger_wsgi.py."""
    import json

    payload = {
        "status": "degraded",
        "layer": "passenger_wsgi",
        "server_loaded": _inner_wsgi is not None,
        "hint": "Passenger works. Run: pip install -r requirements.txt then Restart app.",
    }
    if _server_import_error:
        payload["import_error"] = _server_import_error[-2000:]
    body = json.dumps(payload).encode("utf-8")
    start_response(
        "200 OK",
        [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-cache"),
        ],
    )
    return [body]


def _wsgi_import_error(environ, start_response, tb: str):
    msg = f"Failed to import server.py:\n{tb}".encode("utf-8", errors="replace")
    start_response(
        "500 Internal Server Error",
        [("Content-Type", "text/plain; charset=utf-8"), ("Content-Length", str(len(msg)))],
    )
    return [msg]


def application(environ, start_response):
    path = _wsgi_path(environ)
    if environ.get("REQUEST_METHOD", "GET").upper() == "GET" and path == "/favicon.ico":
        return _favicon_wsgi(environ, start_response)
    if path in ("/health", "/api/health"):
        try:
            inner = _load_server_wsgi()
            return inner(_normalize_proxy_environ(environ), start_response)
        except RuntimeError as exc:
            if _inner_wsgi is None:
                return _wsgi_boot_health(environ, start_response)
            return _wsgi_import_error(environ, start_response, str(exc))
    redirect = _https_redirect(environ, start_response)
    if redirect is not None:
        return redirect
    try:
        inner = _load_server_wsgi()
    except RuntimeError as exc:
        return _wsgi_import_error(environ, start_response, str(exc))
    return inner(_normalize_proxy_environ(environ), start_response)


# Aliases — all must be the same WSGI callable (never bare FastAPI).
app = application
wsgi = application
wsgi_application = application
