"""Launch the installed terminal and serve the exported UI from the local API."""

import argparse
import os
import sys
import webbrowser
from pathlib import Path
from threading import Event, Thread

import uvicorn
from starlette.staticfiles import StaticFiles


def prepare_data(root: Path, template: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    settings = root / ".env"
    if not settings.exists():
        contents = template.read_bytes()
        try:
            with settings.open("xb") as stream:
                stream.write(contents)
        except FileExistsError:
            pass  # A concurrent launch already created the settings file.
    os.chdir(root)
    os.environ.setdefault("FREE_SESSION_DIR", str(root / "var" / "sessions"))


def open_when_ready(server: uvicorn.Server, address: str, stopped: Event) -> None:
    while not stopped.wait(0.1):
        if server.started:
            webbrowser.open(address)
            return


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=3000, help="Local browser port")
    parser.add_argument("--no-browser", action="store_true", help="Skip opening the browser")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    frozen = getattr(sys, "frozen", False)
    bundle = Path(sys._MEIPASS) if frozen else Path(__file__).resolve().parents[1]
    ui = bundle / ("ui" if frozen else "frontend/out")
    if not (ui / "index.html").is_file():
        parser.error("Desktop UI missing. Build the frontend with NIGHTBREW_DESKTOP_BUILD=1.")

    data = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "Nightbrew"
    prepare_data(data, bundle / ".env.example")

    # The API reads .env and restores saved sessions during import.
    from backend.app.main import app

    app.mount("/", StaticFiles(directory=ui, html=True), name="desktop-ui")
    host = "127.0.0.1"
    address = f"http://{host}:{args.port}/"
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=args.port))
    stopped = Event()
    if not args.no_browser:
        Thread(target=open_when_ready, args=(server, address, stopped), daemon=True).start()
    print(f"Nightbrew: {address}", flush=True)
    try:
        server.run()
    finally:
        stopped.set()
    if not server.started:
        sys.exit(1)


if __name__ == "__main__":
    main()
