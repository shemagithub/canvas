"""
cPanel fallback when the panel startup file is set to app.py instead of passenger_wsgi.py.

Entry point in the panel: application  (or app — both are WSGI here)
"""
from passenger_wsgi import application, app, wsgi, wsgi_application

__all__ = ["application", "app", "wsgi", "wsgi_application"]
