"""
Minimal WSGI test — use ONLY to verify cPanel/Passenger wiring.

cPanel → Setup Python App:
  Startup file:  passenger_wsgi_minimal.py
  Entry point:   application

If https://backend.canvastoursafrica.com/health returns JSON {"status":"ok","layer":"minimal"},
Passenger works. Switch startup file back to passenger_wsgi.py and fix pip/deps if needed.
"""
import json
import sys

print("[passenger_wsgi_minimal] loaded", file=sys.stderr, flush=True)


def application(environ, start_response):
    path = (environ.get("PATH_INFO") or "/").split("?")[0]
    if path in ("/health", "/api/health", "/"):
        body = json.dumps(
            {"status": "ok", "layer": "minimal", "message": "Passenger WSGI is working"}
        ).encode("utf-8")
        start_response(
            "200 OK",
            [
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Length", str(len(body))),
            ],
        )
        return [body]
    body = b'{"detail":"not found — switch startup file to passenger_wsgi.py"}'
    start_response(
        "404 Not Found",
        [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
        ],
    )
    return [body]


app = application
wsgi = application
wsgi_application = application
