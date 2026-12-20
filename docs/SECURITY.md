# Security policy and deployment requirements

## Implemented controls

| Threat | Control |
|---|---|
| Unauthorized access | Server-side role and active-account checks on protected requests |
| Cross-class access | Ownership checks in attendance/notes and report dataset SQL; exports use same scope |
| CSRF | Random per-session token on every mutation, including sign-in/sign-out; reject explicit cross-site fetches |
| Password compromise | Salted password hashes; legacy PBKDF2 hashes upgraded on login; unique non-default 12–128 character new passwords |
| Password guessing | Persistent 8 attempts/account and 100/source IP per 15-minute window; separate rate scope for password changes and promotion |
| Stolen/stale session | Random server-side token fingerprint, credential recheck, logout/deactivation/password-change revocation, inactivity and absolute time limits |
| Login/password race | Credential compare-and-swap within a transaction after verification; hashing outside long write locks |
| Stale attendance | Register snapshot version plus audit revision, checked inside the atomic write transaction |
| Destructive year-end change | Exact preview fingerprint and admin reauthentication, typed year and explicit early confirmation |
| XSS, framing, leakage | Jinja escaping, CSP with no inline scripts/styles, no frame ancestors, nosniff, private no-store responses, restrictive permissions/referrer headers |
| SQL injection | Bound parameters; fixed SQL for credential changes; internally generated placeholders for approved record sets |
| Malicious exported formula | Excel cell strings forced to literal text, PDF values escaped |
| Excessive requests | 2 MiB content limit, multipart limits, bounded IDs, report/export row caps |
| Database confidentiality | Owner-only local files/directories, ignored data/keys/backups, consistent backup and integrity checks |
| Operational diagnosis | Authentication and security rejection logs; attendance audit trail; no passwords or session tokens in application log messages |

The inactivity limit uses 30-second timestamp coalescing to reduce SQLite writes; it expires after approximately 30 minutes, with a maximum eight-hour lifetime. School account passwords should not be stored in environment variables; the deployment secret belongs in the host’s secret store. A signed cookie is not encryption: avoid adding sensitive school information to session contents.

## Configuration

| Environment variable | Local | HTTPS deployment |
|---|---|---|
| SMARTATTEND_HTTPS | unset or 0 | 1 |
| SMARTATTEND_SECRET_KEY | securely generated owner-only local file | long random secret provided by host secret store |
| SMARTATTEND_TRUSTED_HOSTS | localhost,127.0.0.1,[::1] | actual comma-separated allowed domain(s) |

Local mode is for localhost only. Production mode rejects HTTP requests, changes the cookie name to a Secure `__Host-` session cookie, uses HSTS, and refuses the known seed passwords. The app does not trust arbitrary client-supplied forwarded headers. It does not create TLS certificates itself.

### Before hosting

- Choose a deployment host with persistent local storage for SQLite. Do not share a WAL database over a network filesystem or replicate the file between servers.
- Rotate shared/sample passwords using offline recovery. Use distinct strong credentials. Keep administrator access private. A public portfolio demo must use only fictional data and a restricted showcase strategy; never expose a real school database or public admin password.
- Use a genuine TLS reverse proxy, correct host allowlist, no direct access to the backend, and secure secret storage. For example, only **behind an HTTPS-only trusted reverse proxy and loopback firewall restriction**, configure Waitress's internal URL scheme:

```bash
# Replace the hostname with the genuine deployment host.
export SMARTATTEND_HTTPS=1
export SMARTATTEND_TRUSTED_HOSTS=your-actual-domain.example
# Set SMARTATTEND_SECRET_KEY using your host's secret manager.
waitress-serve --listen=127.0.0.1:8000 --url-scheme=https app:app
```

The proxy must actually terminate authenticated HTTPS, preserve the permitted Host header, and reject or overwrite client-supplied forwarded headers. Setting the internal scheme alone does **not** provide TLS. Do not use this configuration on a publicly reachable cleartext listener.

- Set OS-level disk encryption and locked-down service permissions; protect every backup. SQLite fields are not encrypted by SmartAttend.
- Use rate limiting at the proxy, monitoring, and appropriate logging/retention rules. Configure log collection and restrict log access.
- Re-audit dependencies before release and apply security updates. An audit finding no known package vulnerability is not proof of absence of bugs.
- Conduct a real independent penetration test, privacy review and access-control review before handling real minors' data. Consider MFA, centralized audit retention, credential provisioning and account recovery appropriate to the institution.

## Threat model and limitations

Trusted: deployment operator, approved administrators and local database filesystem. Untrusted: browser input, path/query IDs, submitted roles and status fields, cross-site requests, forwarded headers, uploaded CSV content and exported names.

Out of scope / remaining: independent penetration test; MFA; infrastructure attacks; compromised admin machines; encryption of database data at rest; system-wide tamper-evident administrative event logs; high-availability/distributed database; deployment-specific legal and privacy requirements. Do not label the app as fully secure or security-certified.

### Vulnerability reporting

If sharing the code publicly, ask users to report security issues privately to the repository owner rather than publishing evidence containing credentials or student records.

## References

- [Flask security considerations](https://flask.palletsprojects.com/en/stable/web-security/)
- [OWASP authentication](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)
- [OWASP session management](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)
- [SQLite WAL](https://www.sqlite.org/wal.html)
