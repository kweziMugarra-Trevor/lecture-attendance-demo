# The original server source is stored in consecutive parts for this demo.
# They are combined and run as app.py, with no third-party loader required.
from pathlib import Path as _Path

_source_dir = _Path(__file__).resolve().parent / "server_source"
_parts = sorted(_source_dir.glob("part*.txt"), key=lambda p: int(p.stem[4:]))
if not _parts:
    raise SystemExit("LectureTrack source bundle is missing: no server_source/part*.txt files found.")

_part_numbers = [int(part.stem[4:]) for part in _parts]
if _part_numbers[0] != 1 or _part_numbers != list(range(1, _part_numbers[-1] + 1)):
    raise SystemExit("LectureTrack source bundle is incomplete: numbered source parts must be consecutive from part1.txt.")

_source = "".join(part.read_text(encoding="utf-8") for part in _parts)
exec(compile(_source, __file__, "exec"))


if __name__ == "__main__":
    # part8 used to start the blocking server before later parts registered
    # their routes. Keep startup here, after the complete bundle has executed.
    if not callable(app.view_functions.get("create_class")):
        raise SystemExit("Startup aborted: required admin route create_class was not registered.")

    # The demo keeps its existing all-interface default for same-Wi-Fi use.
    # Loopback is available for local subprocess tests; no auth checks are skipped.
    _bind_host = os.environ.get("ATTENDANCE_BIND_HOST", "0.0.0.0")
    if _bind_host not in ("0.0.0.0", "127.0.0.1"):
        raise SystemExit("ATTENDANCE_BIND_HOST must be 0.0.0.0 or 127.0.0.1.")

    logging.getLogger("werkzeug").setLevel(logging.ERROR)  # Avoid logging secret URLs.
    print("\nATTENDANCE DEMO — Keep this admin link private:", flush=True)
    print(f"http://127.0.0.1:{PORT}/admin/{ADMIN_TOKEN}", flush=True)
    app.run(host=_bind_host, port=PORT, debug=False)
