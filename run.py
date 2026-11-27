"""Local loopback entry point for running FreeHour during development and marking.

Binds a threaded Werkzeug server to 127.0.0.1, optionally rebuilds the local
SQLite database via an atomic same-filesystem staging directory (`--reset`),
and prints the local URL once the application is ready to accept requests.
"""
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
    """Raised when active or unrecovered SQLite sidecar files block a safe reset."""


def open_local_app(db_file, reset=False):
    """Initialise the Flask app against `db_file`, optionally replacing it atomically.

    When `reset` is False (or `db_file` does not exist yet), `create_app` opens
    or seeds the database in place. When replacing an existing file, the fresh
    database and initial recommender fit are built inside a sibling temporary
    directory first so any failure leaves the original database untouched.
    """
    if not reset or not db_file.exists():
        return create_app(db_file)
    # Refuse to overwrite a database that still has active rollback/WAL sidecars
    # from another running server or an unclean shutdown.
    if any(Path(str(db_file) + suffix).exists() for suffix in ("-journal", "-wal", "-shm")):
        raise ResetUnavailable("SQLite has active or unrecovered files. Stop other servers and reopen the database "
                           "normally before resetting it. Back up the database and its sidecars first.")
    # Stage in `db_file.parent` to guarantee `staged.replace(db_file)` stays on
    # the same filesystem and executes as an atomic rename.
    with TemporaryDirectory(dir=db_file.parent) as folder:
        staged = Path(folder) / "freehour.db"
        app = create_app(staged)
        staged.replace(db_file)
        # Startup closes its bootstrap connections before returning; point future
        # per-request connections at the promoted destination path.
        app.config["DB_PATH"] = str(db_file)
        return app


def main():
    """Parse CLI flags, reserve the loopback port, initialise the app, and serve."""
    parser = argparse.ArgumentParser(description="Run the FreeHour web app")
    parser.add_argument("--reset", action="store_true", help="replace local data; back it up and stop other servers first")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--open-browser", action="store_true", help="open FreeHour in the default browser")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")

    db_file = Path(__file__).resolve().parent / "instance" / "freehour.db"
    # Bind the TCP port with a placeholder 503 responder *before* touching SQLite
    # or launching a browser, so a port conflict aborts cleanly with zero side effects.
    with make_server("127.0.0.1", args.port, Response(status=503), threaded=True) as server:
        try:
            server.app = open_local_app(db_file, reset=args.reset)
        except (sqlite3.DatabaseError, OSError, ValueError, ResetUnavailable) as exc:
            # Condense expected operational/storage errors into an actionable CLI message;
            # unexpected programming errors keep their full traceback for debugging.
            parser.exit(1, f"FreeHour could not start: {exc}\n"
                        "Check the catalogue and database location and permissions. "
                        "Keep a backup before attempting recovery.\n")
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"FreeHour is running at {url}  (demo account: demo / freehour-demo)", flush=True)
        if args.open_browser:
            Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    main()
