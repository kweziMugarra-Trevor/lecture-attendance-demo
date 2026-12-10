# The original server source is stored in consecutive parts for this demo.
# They are combined and run as app.py, with no third-party loader required.
from pathlib import Path as _Path
_source_dir = _Path(__file__).resolve().parent / "server_source"
_parts = sorted(_source_dir.glob("part*.txt"), key=lambda p: int(p.stem[4:]))
_source = "".join(part.read_text(encoding="utf-8") for part in _parts)
exec(compile(_source, __file__, "exec"))
