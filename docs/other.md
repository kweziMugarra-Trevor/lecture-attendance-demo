# Continued

If it differs or wasn't detected, stop the app with Ctrl+C and set the address before restarting:

   ```bat
   set ATTENDANCE_HOST=192.168.1.12
   python app.py
   ```

   Replace the example with your actual laptop Wi-Fi IPv4 address. Then use the new admin link, open the session again and display the new QR. The setting affects only this Command Prompt window. Do not set it to `127.0.0.1` or `0.0.0.0`.
- Keep the laptop awake and `python app.py` running. With the default LAN link, check the phone is on the same Wi-Fi, not mobile data or a guest network that blocks device-to-device traffic. Confirm the firewall allows private-network access. Disable a VPN temporarily if it is interfering. Reload the coordinator page if the current PIN stops refreshing.
- For phone geolocation, use a trusted HTTPS origin that is reachable on the phone and routes securely to this app. Set `ATTENDANCE_PUBLIC_URL=https://attendance.example.edu` in the app environment before starting; this changes the student QR/link only. It does **not** configure TLS or make the Flask development server safe for public exposure. The TLS endpoint/reverse proxy must already be correctly configured and restricted; do not expose the development server to the internet. Leave this unset to preserve the existing HTTP LAN links (which cannot access phone geolocation). Do not use an untrusted certificate or public tunnel for real student data.
- If port 5000 is already in use, stop the other app or set another port before starting: `set ATTENDANCE_PORT=5001` then `python app.py`. The generated links use that port.

## Restart, storage and removal

For later use, open Command Prompt in the extracted folder and run:

```bat
.venv\Scripts\activate
python app.py
```

Use the **new** admin link printed after each restart; older admin links and previous PINs will no longer work. Sessions and entries persist in the local `attendance.sqlite3` file next to `app.py`; only the admin secret and PIN signing key change on restart. Stop the app with Ctrl+C. To reset demo data, first stop the app, then delete `attendance.sqlite3` (this permanently removes all saved sessions). Store, share, and delete any CSV exports responsibly; deleting the database does not delete exported files.

Optional advanced configuration: `ATTENDANCE_HOST` sets the advertised LAN IPv4 address, `ATTENDANCE_PUBLIC_URL` sets a trusted HTTPS origin for the student link/QR only, `ATTENDANCE_PORT` changes the listening port (default 5000), and `ATTENDANCE_DB` sets the SQLite file path (default `attendance.sqlite3` in this folder). The server always binds `0.0.0.0`; `ATTENDANCE_HOST` changes the QR address, not the bind address. No secret needs to be configured or stored.

## Important limits

A QR and short-lived PIN can be relayed to someone elsewhere, and names/numbers can be entered by someone else. This is **not proof of presence or identity**. Basic rate limiting and a private random admin URL are not a complete security solution. The built-in Flask development server serves HTTP and is not production-ready; any HTTPS must come from a separately secured TLS endpoint, and learning the admin URL grants coordinator access. Do not expose the development server to the public internet. Student location is checked only on submission and is not stored, but browser coordinates can be spoofed and are not proof of presence. No continuous camera monitoring or student password is used. Review privacy, retention, access controls and university policy before considering any real deployment.

## Student accounts and check-in security notes

The student flow now asks for the rotating lecture code first, then a student-number/password login or new registration. New registrations collect a name, student number and university email, email a one-time code, and create the account only after that code is verified and a password of at least 12 characters is set. Passwords use Werkzeug scrypt hashes. Password reset codes go only to the verified address already stored for that student. Successful login/registration returns to the same lecture session; check-in uses the account identity from the database, never identity fields from the browser. A code accepted while the session is open grants a signed, session-specific ten-minute pass; changing the six-digit code does not interrupt that pass, but expiration or session closure does. Authenticated sessions have an eight-hour absolute lifetime, and password reset revokes existing sessions. Phone check-in retains the server-side 8 metre location rule. Coordinator manual entry remains available and is explicitly a separate route.

### Required deployment configuration

This code does **not** terminate HTTPS and is **not production-ready**. The old laptop/LAN HTTP link is demo-only. Before any real student use, put the app behind a correctly configured HTTPS reverse proxy and configure:

- `ATTENDANCE_PRODUCTION=1`
- `ATTENDANCE_PUBLIC_URL=https://<your-approved-host>` (HTTPS origin only; this is intentionally not guessed)
- `ATTENDANCE_SECRET_KEY=<at least 32 random characters from a secret manager>`
- `STUDENT_EMAIL_DOMAINS=<comma-separated exact university-approved email domains>`; no Muni domain is presumed. Registration is disabled until the university supplies the authoritative domain(s).
- SMTP: `SMTP_HOST`, `SMTP_PORT` (STARTTLS, normally 587), `SMTP_USER`, `SMTP_PASSWORD`, and `SMTP_FROM`. Delivery fails closed when configuration is absent or TLS/auth/send fails. Never commit these credentials.
- `ATTENDANCE_DB=<persistent writable database path>`; current storage is local SQLite and is not a managed/replicated database. Protect it, back it up, and plan migration/backup/restore before production.

The code now refuses to start at all with `ATTENDANCE_PRODUCTION=1`: no institutional student-number-to-email verification or shared rate limiter exists in this implementation. This is an intentional fail-closed guard, not a supported deployment mode. HTTPS origin/key checks and Secure, HttpOnly, SameSite=Lax cookie settings are present for future work, but do not make the app production-ready. Proxy TLS/header behavior, DNS, mail sender authorization/deliverability, firewalling, secret rotation, database backup, monitoring, incident response, and institutional identity policy still need deployment-owner review. Rate limits currently live in process memory, so multiple workers/replicas do not share a common throttle; production needs a shared limiter (for example Redis) or a single-worker constraint. SQLite will not suit multiple application hosts. Email possession confirms control of that mailbox only; it does **not** establish that a student number belongs to that person. Student-number ownership requires an approved institutional verification source or staff process. Browser coordinates can be spoofed and do not prove presence. Use synthetic data until those controls and HTTPS are actually deployed.

### Tests

Run `python -m unittest discover -s tests -v`. The auth suite mocks the email sender and uses synthetic students; it never sends real mail. It exercises registration, invalid/expired one-time codes, domain allow-listing, duplicate prevention, password login/reset, CSRF, session revocation after password reset, legacy account-schema migration, the session-bound pass, identity non-overrides, production-mode fail-closed startup, location check-in and the existing coordinator/manual and room tests.
