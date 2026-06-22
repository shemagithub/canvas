"""
Some LiteSpeed / Passenger setups look for a module named `wsgi.py`.

Preferred startup file: passenger_wsgi.py  (entry point: application)
This module re-exports the same WSGI callable.

ASGI (local dev only):  uvicorn server:asgi_app
WSGI (Passenger/cPanel): application / wsgi / wsgi_application / app
"""
from passenger_wsgi import application, app, wsgi, wsgi_application

__all__ = ["application", "app", "wsgi", "wsgi_application"]
