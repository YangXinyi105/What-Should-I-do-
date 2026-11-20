"""Start FreeHour locally:  python run.py   (add --reset to rebuild the database)."""
import argparse
from pathlib import Path

from freehour.app import create_app

parser = argparse.ArgumentParser(description="Run the FreeHour web app")
parser.add_argument("--reset", action="store_true", help="delete and re-seed the database")
parser.add_argument("--port", type=int, default=5000)
args = parser.parse_args()

db_file = Path(__file__).parent / "instance" / "freehour.db"
if args.reset and db_file.exists():
    db_file.unlink()

app = create_app(db_file)
print(f"FreeHour is running at http://127.0.0.1:{args.port}  (demo account: demo / freehour-demo)")
app.run(host="127.0.0.1", port=args.port, debug=False)
