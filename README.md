# LectureTrack — local attendance demo

A beginner-friendly demonstration, not a production attendance or identity system. It runs on your Windows laptop and lets nearby phones open a student form over the **same Wi-Fi**, or through a separately configured trusted HTTPS endpoint. It does not publish or automatically host anything on the internet.

## Before starting

- Install Python 3 from https://www.python.org/downloads/ if needed (during installation select **Add Python to PATH**). You need internet to install the Python packages the first time. The app itself does not need internet after installation.
- Use **fictional test names and numbers only**. By default this demo uses HTTP, not HTTPS: names, numbers, PINs, location requests and even the admin link may be visible to someone monitoring or controlling the network. The SQLite database and exported CSV are not encrypted either. Do not use this for sensitive or real student data without a proper security and privacy review, consent/notice and institutional approval.
- Anyone with the private admin link has full administrator access to the app, including coordinator assignments, attendance lists and CSV. Never show or send that link to students. Keep your laptop and browser private. Separately, assigned coordinators sign in with an existing verified LectureTrack account and can manage only the registered classes an administrator grants them. The student QR and student link are safe to display, but their PIN can be shared. Coordinator sign-in sends the account password to this demo; on the default HTTP setup, it is not protected in transit. Use only throwaway demo accounts and passwords that are not reused anywhere else. Do not enter an institutional password; real accounts require a properly secured HTTPS service and institutional security review.

## Saved classroom locations (demo feature)

The coordinator page can capture a named room's latitude/longitude with the browser's geolocation permission, show the browser-reported accuracy in metres, then save only after an explicit confirmation. Existing rooms can be recaptured; new sessions can optionally select a saved room. A session stores a copy of that room's name, coordinates, accuracy and capture time, so correcting the saved room later does not change past sessions. Existing sessions are migrated with no room/location assigned.

Browser geolocation requires a secure context: HTTPS, or localhost. The demo's ordinary HTTP address on a phone over Wi-Fi is not secure for this API, so location capture there will be unavailable unless the app is served through HTTPS. Phone check-in requires a fresh browser-reported position no more than 8 metres from the saved room centre. It uses a Haversine distance check and rejects missing, invalid, stale or out-of-range positions. The browser's accuracy estimate is not used to widen this 8 m radius; this compares the reported point only. Browser location may come from GPS, Wi-Fi, cellular networks or other sources, so it is not GPS-only and can be inaccurate. A real student may be rejected; the coordinator can use the existing Manual entry. The submitted student position is checked for that request and is not saved. Room coordinates are precise location data and are stored unencrypted in SQLite; use fictional/test locations only and do not expose the admin link or database. Client-supplied coordinates can be spoofed and do not prove physical presence.

## First-time setup on Windows

1. Extract the ZIP: right-click it, select **Extract All**, and open the extracted `attendance-demo` folder. Do not run it from inside the ZIP.
2. Click the folder address bar, type `cmd`, and press Enter. This opens Command Prompt in that folder.
3. Enter these commands one at a time:

   ```bat
   py -m venv .venv
   .venv\Scripts\activate
   python -m pip install -r requirements.txt
   python app.py
   ```

   If `py` is not recognised, install Python and reopen Command Prompt. If package installation fails, check your internet connection. If Windows says it cannot find `app.py`, make sure the Command Prompt is in the extracted folder.
4. Leave that Command Prompt window open. It prints a **private admin link**, such as `http://127.0.0.1:5000/admin/<random-secret>`. Copy the complete actual link from your own window and open it in the laptop browser. The example is not a working link. The secret is random and changes whenever the app restarts; there are no default login credentials. Never publish the link or share your screen with the address bar visible.
5. If Windows Defender Firewall asks, allow Python on **private networks** for this test (do not enable public networks). The app intentionally listens on **0.0.0.0**, meaning all network interfaces, so local phones can reach it. It may also be reachable by others on those networks: use only a trusted private network, and stop the app after the demo. If you do not want to allow this network access, do not run the demo. Firewall rules and network isolation still apply.

## Class-scoped coordinator access

1. From the private administrator page, register each class using a stable class label (for example, programme and year). Assign an existing verified LectureTrack account by its verified email address. New accounts must complete student email verification and registration first.
2. The account holder opens the public home page and selects **Class coordinator sign in**, using their existing student number and password. Access is granted only to classes assigned by the administrator; it is not a general administrator login and cannot create or change assignments.
3. A coordinator can create sessions within an assigned class and manage only sessions whose server-stored class ID matches that assignment. The coordinator cannot choose their own class scope by editing programme text or form values. The administrator can also associate a session with a registered class when creating it.
4. Revoking an assignment takes effect on the next request. Existing sessions are migrated with no class assigned and are **not** auto-associated based on their programme text; only the administrator can continue managing those legacy sessions. Class registration/assignment and all coordinator actions are CSRF-protected. This remains a local demo, not a production identity or authorization service.

## Correcting attendance entries

An administrator or an assigned coordinator can correct a spelling mistake or student number, or remove an entry recorded against the wrong person. Coordinators can act only on sessions in classes currently assigned to their verified account; access is checked again at write time. Corrections change only the attendance snapshot, not a student's account or identity record. Student-number normalization and the existing per-session duplicate rule also apply to corrections.

Every edit or removal requires a reason. Removal requires an additional explicit confirmation. Changes are committed together with a persistent audit record containing the actor (administrator role or coordinator account ID/name), timestamp, reason, and before/after values. The session page shows only that session's audit history, including entries later removed. Corrections remain available after a session is closed but never reopen or otherwise change its status; new attendance submissions remain disabled. Stale forms are rejected rather than overwriting a newer edit. The audit history is stored in the same unencrypted SQLite database and is not included in the CSV export. Continue using synthetic data only.

## Make and run a session

1. Connect the laptop and student phones to the **same private Wi-Fi**. Some school/guest Wi-Fi networks prevent devices from communicating even when on the same Wi-Fi; a suitable private hotspot or another network may be needed.
2. On the admin page enter course/programme, unit and code, lecturer and coordinator, date, semester, and lecture start and end times (same day, end later than start). The app calculates the day and year from the date.
3. Create the session with a saved room selected. Phone check-in is disabled for sessions without a room; manual entries still work. Display the QR and changing six-digit code **without showing the browser address bar or private admin URL**. The QR contains only the student link, not the admin secret. The code refreshes every 60 seconds; if it expires while typing, use the newest one.
4. Students open the link in a browser, enter a fictional name, number and current code, then allow a fresh location check. The browser may use GPS, Wi-Fi, cellular or other available sources; it must report within 8 m of the saved room centre. A position is checked for the request, not saved. Geolocation requires HTTPS (or localhost on the same device); ordinary phone-on-LAN HTTP cannot request it. Weak or inaccurate location can reject a student, so use Manual entry as fallback. No camera video is received.
5. For someone without a smartphone, the coordinator enters their name and number in **Manual entry**. The same duplicate check applies.
6. The coordinator reloads the session page to see the updated list and can export it with **Export CSV**. Optional lecturer/coordinator acknowledgment fields accept typed names or notes; **these are not legally verified signatures**. If handwritten signatures are required, print the exported CSV and sign on paper.
7. Select **Close attendance** when done. This stops both phone and manual entries permanently for that session in this demo. Other sessions remain separate.

The student number is checked case-insensitively with spaces ignored within a session; another session can use the same number. Values that could be interpreted as spreadsheet formulas are prefixed in exports.

## Connecting phones / troubleshooting

- The laptop admin URL uses `127.0.0.1` only on the laptop. A phone's `127.0.0.1` points to the phone itself. With the default HTTP LAN setup, the student QR uses your **laptop's Wi-Fi IPv4 address**, for example `http://192.168.1.12:5000/join/...` (your actual address will differ). For geolocation on phones, configure a trusted HTTPS origin as described below.
- The app attempts to detect this address and prints it at startup. VPNs, multiple adapters or unusual networks can make it choose the wrong one. In a separate Command Prompt, run `ipconfig`, find **IPv4 Address** under your connected Wi-Fi adapter, and compare it with the student link.

[More](docs/other.md)
