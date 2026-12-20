"""WSGI entry point for a single-worker, HTTPS-only PythonAnywhere demo."""

import os
from importlib import import_module
from ipaddress import ip_address
from database import DATABASE_PATH

# These files are generated locally on the hosting account, never committed.
config = DATABASE_PATH.parent
os.environ["SMARTATTEND_HTTPS"] = "1"
os.environ["SMARTATTEND_SQLITE_JOURNAL"] = "DELETE"
os.environ["SMARTATTEND_TRUSTED_HOSTS"] = (
    (config / ".deployment-domain").read_text().strip()
)
os.environ["SMARTATTEND_SECRET_KEY"] = (config / ".session-key").read_text().strip()

flask_app = import_module("app").app


def application(environ, start_response):
    # PythonAnywhere's load balancer supplies X-Real-IP. Only use this entry
    # point behind that managed ingress, not as a directly exposed server.
    # Do not accept X-Forwarded-For, Host or scheme from arbitrary headers.
    try:
        address = ip_address(environ.get("HTTP_X_REAL_IP", ""))
    except ValueError:
        pass
    else:
        environ["REMOTE_ADDR"] = str(address)
    return flask_app(environ, start_response)
