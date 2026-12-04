"""Run FreeHour locally and optionally rebuild its SQLite database."""

import argparse
import sqlite3
import webbrowser
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from werkzeug.serving import make_server
from werkzeug.wrappers import Response

from freehour.app import create_app


class ResetUnavailable(RuntimeError):
    """The database cannot be reset safely while SQLite sidecar files exist."""


def open_local_app(db_file, reset=False):
    """Open the app, rebuilding `db_file` first when `reset` is requested."""
    if not reset or not db_file.exists():
        return create_app(db_file)
    # Sidecar files may belong to a running server or contain recovery data.
    if any(
        Path(str(db_file) + suffix).exists() for suffix in ("-journal", "-wal", "-shm")
    ):
        raise ResetUnavailable(
            "SQLite has active or unrecovered files. Stop other servers and reopen the database "
            "normally before resetting it. Back up the database and its sidecars first."
        )
    # A sibling temporary file lets replace() use an atomic rename.
    with TemporaryDirectory(dir=db_file.parent) as folder:
        staged = Path(folder) / "freehour.db"
        app = create_app(staged)
        staged.replace(db_file)
        # New requests must use the final path, not the temporary one.
        app.config["DB_PATH"] = str(db_file)
        return app


def main():
    """Parse CLI flags, reserve the loopback port, initialise the app, and serve."""
    parser = argparse.ArgumentParser(description="Run the FreeHour web app")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="replace local data; back it up and stop other servers first",
    )
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument(
        "--open-browser",
        action="store_true",
        help="open FreeHour in the default browser",
    )
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")

    db_file = Path(__file__).resolve().parent / "instance" / "freehour.db"
    # Reserve the port before changing the database or opening a browser.
    with make_server(
        "127.0.0.1", args.port, Response(status=503), threaded=True
    ) as server:
        try:
            server.app = open_local_app(db_file, reset=args.reset)
        except (sqlite3.DatabaseError, OSError, ValueError, ResetUnavailable) as exc:
            # Expected startup problems get a short message. Coding errors still show a traceback.
            parser.exit(
                1,
                f"FreeHour could not start: {exc}\n"
                "Check the catalogue and database location and permissions. "
                "Keep a backup before attempting recovery.\n",
            )
        url = f"http://127.0.0.1:{server.server_port}"
        print(
            f"FreeHour is running at {url}  (demo account: demo / freehour-demo)",
            flush=True,
        )
        if args.open_browser:
            Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    main()
