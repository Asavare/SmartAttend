# Deploy the portfolio demonstration on PythonAnywhere Free

This setup is for one worker with fictional records, not a real school.
PythonAnywhere uses network-backed storage; this deployment uses SQLite's
rollback journal (DELETE) instead of WAL. Network-filesystem locking and
free-tier quotas remain limitations, so back up your data regularly. A real
school should use managed PostgreSQL and an independently reviewed deployment.

## Update the local repository

Extract the deployment patch. Copy database.py, deploy_demo.py,
pythonanywhere_wsgi.py and this file (into docs/) into the existing project.
Review the diff, check the tests, and commit and push these four files. Do not
run deploy_demo.py locally, and do not add your SQLite database to Git.

## PythonAnywhere Bash console

For a newly created account (Python 3.12):

```bash
cd ~
git clone https://github.com/Asavare/SmartAttend.git
cd SmartAttend
python3.12 -m venv ~/.virtualenvs/smartattend
source ~/.virtualenvs/smartattend/bin/activate
python -m pip install --no-cache-dir -r requirements.txt
python deploy_demo.py
```

Use the exact hostname displayed by the PythonAnywhere account (without a
scheme or path). Set two distinct, strong passwords for admin and teacher01.
All other teacher passwords are replaced by random, undisclosed values. The
script refuses to overwrite an existing database or configuration. It creates
fictional records and an owner-only deployment secret. If setup fails midway,
do not rerun or delete files blindly; first inspect the console error. The
configuration files must both exist for WSGI to start.

## Web tab

1. Add a new web app, select Manual configuration, and select Python 3.12.
2. Set Virtualenv to /home/YOUR_USERNAME/.virtualenvs/smartattend (substitute your account username).
3. Open the WSGI configuration file from the Web tab. Replace its contents with:
   
```python
import sys
from pathlib import Path

project = Path.home() / "SmartAttend"
sys.path.insert(0, str(project))

from pythonanywhere_wsgi import application
```

4. Enable Force HTTPS and press Reload. Do not add a static mapping to the
   project's root or data folder; Flask serves static files itself.
5. Visit the HTTPS URL. No data or secret should ever be served by a URL.

The entry point uses the exact allowed hostname configured during bootstrap,
a securely generated secret, and the production security configuration.
It trusts only PythonAnywhere's documented X-Real-IP for the client IP, not
arbitrary forwarded scheme headers. The app checks the WSGI HTTPS scheme; if
an HTTPS request is rejected, examine the host configuration, do NOT disable
HTTPS protection.

## Verify the deployment

- HTTP redirects to HTTPS, or is rejected. HTTPS login renders normally.
- Inspect response headers: HSTS; Secure, HttpOnly, SameSite=Lax session cookie.
- Log in to the new admin and teacher01 accounts in separate browser sessions.
  Default sample credentials must fail. Never publish the admin credentials.
- Teacher cannot access admin or other class-subject records.
- Save one attendance record in fictional data; reload the web app; check that
  the record persists. Review error logs if the operation fails.
- Make a backup using the console, inside the project with the venv active:
  `python maintenance.py backup`. Backups stay in data/ and are private.
- Inspect free-tier storage/CPU quotas and renew the app before expiration.

For source updates, pull only committed code on the console, install updated
requirements if needed, and reload via Web. Never reseed an existing site.
If a change needs migration, stop and back up first.

## References

- https://help.pythonanywhere.com/pages/Flask/
- https://help.pythonanywhere.com/pages/FreeAccountsFeatures/
- https://help.pythonanywhere.com/pages/ForcingHTTPS/
- https://help.pythonanywhere.com/pages/WebAppClientIPAddresses/
- https://help.pythonanywhere.com/pages/KindsOfDatabases/
- https://www.sqlite.org/wal.html
