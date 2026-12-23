# LectureTrack — local attendance demo

LectureTrack is a local Flask demonstration for creating lecture attendance sessions, recording check-ins from nearby phones or by coordinator entry, and exporting a session list as CSV. It is intended for testing with fictional data—not as a production attendance, identity, or records system.

> **Use fictional names and student numbers only.** The default setup uses HTTP, a local SQLite database, and an administrator link that grants full access. Do not use real student data, real account passwords, or a public network without a separate security and privacy review and institutional approval.

## Features in this demo

- Creates a lecture session with programme/course, unit, lecturer, coordinator, date, semester, and start/end time details.
- Supports manual coordinator entries and student check-ins using a QR/student link plus a changing six-digit code (refreshes every 60 seconds).
- Supports saved classroom locations. Phone check-in requires a fresh browser-reported location within 8 metres of the saved room centre. The submitted student position is checked for that request and is not saved; the saved room coordinates are stored in SQLite.
- Shows attendance for a session and exports it as CSV. Duplicate student numbers are checked within the session; export values that could be treated as spreadsheet formulas are prefixed.
- Includes class-scoped coordinator access and test coverage in `tests/`.

Location is not proof of presence: browser location may use GPS, Wi-Fi, cellular, or other sources, may be inaccurate, and can be spoofed. Use manual entry when the browser cannot get an acceptable location. Typed lecturer/coordinator acknowledgements are not legally verified signatures.

## Requirements and first run (Windows)

Install Python 3 and use Command Prompt in the extracted repository folder. Internet is needed to install packages the first time; the app does not need internet after installation.

```bat
py -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python app.py
```

If `py` is unavailable, install Python and reopen Command Prompt. The dependencies are Flask, `qrcode[pil]`, and Werkzeug, with their version ranges listed in `requirements.txt`.

Keep the Command Prompt open. At startup the app prints a private administrator URL such as `http://127.0.0.1:5000/admin/<random-secret>`; the actual secret changes on every restart. Open the actual URL printed in your own terminal on the laptop. There are no default login credentials. Anyone with this link has administrator access—never show or send it to students. Stop the app with `Ctrl+C` when finished.

## Phone access and location

The app listens on all network interfaces by default so phones on the same trusted private Wi-Fi can reach it. This also means other devices on that network may be able to reach the demo. Firewall and network isolation still apply; do not allow public-network exposure. The printed administrator URL is for the laptop, while the student QR/link uses the laptop's LAN address. A phone's `127.0.0.1` refers to the phone itself, not the laptop.

On ordinary HTTP over Wi-Fi, modern phone browsers do not provide geolocation because it requires a secure context. Phone location check-in therefore needs a trusted HTTPS origin; setting `ATTENDANCE_PUBLIC_URL` only changes the student link and does not configure TLS or make Flask's development server suitable for public exposure. See [`docs/other.md`](docs/other.md) for network and HTTPS notes. Manual entry remains available for the demo.

Room coordinates are precise location data and are stored unencrypted. Student coordinates are validated for the check-in but not retained. The location test is not an anti-spoofing or identity-verification control.

## Coordinator and session workflow

1. From the private admin page, register classes and assign existing verified demo accounts as coordinators. Coordinators can manage only sessions associated with their assigned classes; legacy sessions without a class remain administrator-managed.
2. Create a session and, if phone check-in is intended, select a saved room. Phone check-in is disabled without a room; manual entry can still be used.
3. Display the student QR/link and current code without revealing the admin URL or browser address bar. Students enter fictional details and the current code; the coordinator can use manual entry as a fallback.
4. Review the session list and export CSV. Close attendance when finished; closing prevents further entries for that session in the demo.

Optional names/notes typed into acknowledgment fields are not legally verified signatures. Print the CSV for handwritten signatures if required by a classroom exercise.

## Tests and project files

Run the included standard-library `unittest` suite from the repository root:

```bat
python -m unittest discover -s tests -v
```

`app.py` assembles the numbered source parts in `server_source/part1.txt` through `part11.txt` before starting Flask. Keep all numbered parts together and in sequence. The HTML templates and browser assets live in `templates/` and `static/`.

## Security limitations

The SQLite database, exported CSV, and stored room coordinates are not encrypted. On the default HTTP setup, names, numbers, PINs, location requests, coordinator credentials, and the admin link may be visible to parties able to monitor or control the network. Coordinator sign-in uses a throwaway demo account; never enter an institutional or reused password. The six-digit session code can be shared and does not verify identity. The location check does not prove a person was physically present. Use only a trusted private network, protect the laptop and administrator URL, and stop the server after testing.

This is not production-ready and has not received an independent security review. Do not deploy it publicly or use it for official attendance records.
