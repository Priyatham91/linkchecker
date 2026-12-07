"""Flask web UI for WebSlinger 🕷️ — the Help Center Link Checker.

When run directly (or as a bundled .exe), starts a local server on port 5000
and opens the browser automatically. Users upload their article list, watch
live progress, and download the Excel report when done.
"""

from __future__ import annotations

import json
import shutil
import sys
import threading
import time
import webbrowser
from dataclasses import asdict
from pathlib import Path
from werkzeug.utils import secure_filename

# ---------------------------------------------------------------------------
# Path resolution — works both in development and in a PyInstaller bundle
# ---------------------------------------------------------------------------

if getattr(sys, "frozen", False):
    # Running as a compiled .exe — resources are in sys._MEIPASS
    EXE_DIR = Path(sys.executable).parent
    BUNDLE_DIR = Path(sys._MEIPASS)  # type: ignore[attr-defined]
else:
    EXE_DIR = Path(__file__).parent
    BUNDLE_DIR = EXE_DIR

# Add bundle dir to sys.path so our src/ package is importable
if str(BUNDLE_DIR) not in sys.path:
    sys.path.insert(0, str(BUNDLE_DIR))

# On first run, self-install the default config.yaml next to the exe so
# users can edit it without digging into the bundle.
_config_src = BUNDLE_DIR / "config.yaml"
_config_dst = EXE_DIR / "config.yaml"
if not _config_dst.exists() and _config_src.exists():
    shutil.copy(_config_src, _config_dst)

# Runtime directories (created on startup)
INPUT_DIR = EXE_DIR / "input"
OUTPUT_DIR = EXE_DIR / "output"
LOG_DIR = EXE_DIR / "logs"
for _d in (INPUT_DIR, OUTPUT_DIR, LOG_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Flask app
# ---------------------------------------------------------------------------

from flask import Flask, Response, jsonify, render_template, request, send_file, send_from_directory  # noqa: E402
import markdown  # noqa: E402

app = Flask(__name__, template_folder=str(BUNDLE_DIR / "templates"))

# ---------------------------------------------------------------------------
# Job state — shared between the scan thread and SSE clients
# ---------------------------------------------------------------------------

_events: list[dict] = []
_events_cond = threading.Condition()
_scan_active = False
_scan_done = False
_output_file: Path | None = None


def _reset_state() -> None:
    global _events, _scan_active, _scan_done, _output_file
    _events = []
    _scan_active = False
    _scan_done = False
    _output_file = None


def _emit(event_type: str, **kwargs: object) -> None:
    """Append an event and wake any waiting SSE clients."""
    with _events_cond:
        _events.append({"event": event_type, **kwargs})
        _events_cond.notify_all()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index() -> str:
    return render_template("index.html")


@app.route("/guide")
def guide() -> str:
    """Render README.md as a styled HTML page — opened in a separate tab."""
    readme_path = BUNDLE_DIR / "README.md"
    if not readme_path.exists():
        return render_template("guide.html", content="<p>User guide not found.</p>", toc="")
    text = readme_path.read_text(encoding="utf-8")
    md = markdown.Markdown(extensions=["tables", "fenced_code", "toc"])
    html = md.convert(text)
    return render_template("guide.html", content=html, toc=md.toc)


@app.route("/docs/screenshots/<path:filename>")
def guide_screenshot(filename: str):
    """Serve screenshots embedded in the README-based in-app guide."""
    screenshot_dir = BUNDLE_DIR / "docs" / "screenshots"
    return send_from_directory(str(screenshot_dir), filename)


@app.route("/upload", methods=["POST"])
def upload():
    global _scan_active

    with _events_cond:
        if _scan_active:
            return jsonify({"error": "A scan is already running. Please wait."}), 409
        _reset_state()
        _scan_active = True

    if "file" not in request.files:
        _scan_active = False
        return jsonify({"error": "No file provided"}), 400

    f = request.files["file"]
    if not f.filename:
        _scan_active = False
        return jsonify({"error": "Empty filename"}), 400

    safe_name = secure_filename(f.filename)
    if not safe_name or Path(safe_name).suffix.lower() not in {".xlsx", ".csv"}:
        _scan_active = False
        return jsonify({"error": "Upload an .xlsx or .csv article list."}), 400
    upload_path = (INPUT_DIR / safe_name).resolve()
    if upload_path.parent != INPUT_DIR.resolve():
        _scan_active = False
        return jsonify({"error": "Invalid upload filename."}), 400
    f.save(str(upload_path))

    threading.Thread(target=_do_scan, args=(upload_path,), daemon=True).start()
    return jsonify({"status": "started", "filename": safe_name})


@app.route("/progress")
def progress():
    """Server-Sent Events endpoint — streams scan progress to the browser."""
    def generate():
        idx = 0
        while True:
            with _events_cond:
                # Wait until there are unsent events or the scan is done
                while idx >= len(_events):
                    timed_out = not _events_cond.wait(timeout=20)
                    if timed_out:
                        yield "data: {\"event\":\"ping\"}\n\n"
                        if not _scan_active and _scan_done:
                            return
                        continue
                item = _events[idx]
                idx += 1

            yield f"data: {json.dumps(item)}\n\n"
            if item.get("event") in ("complete", "error"):
                return

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.route("/download")
def download():
    if _output_file and _output_file.exists():
        return send_file(
            str(_output_file),
            as_attachment=True,
            download_name="broken_links.xlsx",
        )
    return jsonify({"error": "No output file available yet"}), 404


@app.route("/status")
def status():
    return jsonify({"running": _scan_active, "done": _scan_done})


# ---------------------------------------------------------------------------
# Background scan
# ---------------------------------------------------------------------------

def _do_scan(filepath: Path) -> None:
    global _scan_active, _scan_done, _output_file

    try:
        from main import run as run_pipeline  # imported here to avoid circular at module load

        def on_progress(event: str, data: dict) -> None:
            _emit(event, **data)

        _emit("log", level="info", message=f"Loaded \"{filepath.name}\"")

        stats = run_pipeline(
            input_file=filepath,
            config_file=EXE_DIR / "config.yaml",
            output_dir=OUTPUT_DIR,
            log_dir=LOG_DIR,
            on_progress=on_progress,
        )

        _output_file = OUTPUT_DIR / "broken_links.xlsx"

        # Convert dataclass to plain dict for JSON serialisation
        stats_dict = asdict(stats) if hasattr(stats, "__dataclass_fields__") else vars(stats)

        _emit("complete", stats=stats_dict)

    except Exception as exc:  # noqa: BLE001
        import traceback
        _emit("error", message=str(exc), detail=traceback.format_exc())

    finally:
        with _events_cond:
            _scan_active = False
            _scan_done = True
            _events_cond.notify_all()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _open_browser(port: int) -> None:
    time.sleep(1.2)
    webbrowser.open_new_tab(f"http://127.0.0.1:{port}")


if __name__ == "__main__":
    PORT = 5000
    print("=" * 50)
    print("  WebSlinger 🕷️  —  Help Center Link Checker")
    print(f"  Running at http://127.0.0.1:{PORT}")
    print("  Close this window to stop the server.")
    print("=" * 50)

    threading.Thread(target=_open_browser, args=(PORT,), daemon=True).start()
    app.run(host="127.0.0.1", port=PORT, debug=False, use_reloader=False, threaded=True)
