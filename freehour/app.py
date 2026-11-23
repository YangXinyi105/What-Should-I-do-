"""FreeHour web application: a Flask REST API plus a single-page frontend.

Run with `python run.py` and open http://127.0.0.1:5000
"""
import json
import math
import re
import sqlite3
from contextlib import closing
from copy import copy
from functools import wraps
from pathlib import Path
from threading import Lock

from flask import Flask, Response, g, jsonify, request, send_from_directory
from werkzeug.exceptions import BadRequest, InternalServerError, MethodNotAllowed, RequestEntityTooLarge

from evaluation.artifacts import artifact_directory

from . import __version__, auth, db
from .catalogue import load_vocabulary, summary
from .recommender import Context, FreeHourRecommender, UserProfile

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parent
RESULTS_DIR = PROJECT_DIR / "evaluation" / "results"
PUBLIC_CHARTS = ("algorithms.png", "cold_start.png", "dataset.png", "diversity_tradeoff.png")
COOKIE = "fh_session"
CSRF_HEADER = "X-FreeHour"            # custom header: browsers block it cross-site without CORS
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")
TAG_STEP = 0.1                        # how much a like/dislike moves each interest tag
VIDEO_CDN = "https://d8j0ntlcm91z4.cloudfront.net"   # MotionSites background videos (see CREDITS.md)
# Stable IDs of optional onboarding examples from the original Wuhan catalogue.
QUICK_RATE_IDS = (1, 41, 61, 97, 79, 29, 115, 149)


class Engine:
    """Cache a complete model for a committed SQLite ratings revision."""

    def __init__(self, db_path, vocab):
        self._lock = Lock()
        with closing(db.connect(db_path, existing=True)) as conn:
            conn.execute("BEGIN")
            self.activities = db.all_activities(conn)
            self.by_id = {a["id"]: a for a in self.activities}
            self.revision = self._revision(conn)
            labels = {key: c["label"] for key, c in vocab["categories"].items()}
            self.recommender = FreeHourRecommender(self.activities, db.all_ratings(conn), labels)
            # Older databases allowed a private account to reuse the deleted demo name.
            row = conn.execute("SELECT * FROM users WHERE username = ?", (db.DEMO_USERNAME,)).fetchone()
            self.demo_id = None
            if row and auth.verify_password(db.DEMO_PASSWORD, row["password_hash"], row["salt"]):
                self.demo_id = row["id"]

    @staticmethod
    def _revision(conn):
        return conn.execute("SELECT revision FROM rating_revision WHERE singleton = 1").fetchone()[0]

    def snapshot(self, conn):
        # The caller's read transaction pins both the revision and the rating rows.
        revision = self._revision(conn)
        with self._lock:
            if revision == self.revision:
                return self.recommender
            updated = copy(self.recommender)  # features are fixed; update_ratings replaces fitted arrays
            updated.update_ratings(db.all_ratings(conn))
            if revision > self.revision:
                self.revision, self.recommender = revision, updated
            return updated


def create_app(db_path=None, synthetic_users=300):
    app = Flask(__name__, static_folder=str(PACKAGE_DIR / "static"), static_url_path="/static")
    app.json.sort_keys = False
    app.json.ensure_ascii = False
    app.config["DB_PATH"] = str(Path(db_path or PROJECT_DIR / "instance" / "freehour.db").absolute())
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
    db.init_db(app.config["DB_PATH"], synthetic_users)
    vocab = load_vocabulary()
    engine = Engine(app.config["DB_PATH"], vocab)
    app.extensions["freehour"] = engine

    # ------------------------------------------------------------ plumbing
    def conn():
        if "conn" not in g:
            g.conn = db.connect(app.config["DB_PATH"], existing=True)
        return g.conn

    @app.teardown_appcontext
    def close_connection(_exc):
        # Closing rolls back uncommitted writes after an exception, including a failed commit.
        c = g.pop("conn", None)
        if c is not None:
            c.close()

    @app.before_request
    def prepare_api_request():
        if not request.path.startswith("/api/"):
            return
        if request.method in ("POST", "PUT", "DELETE") and request.headers.get(CSRF_HEADER) != "1":
            return error("Missing request header", 403)
        if request.method in ("GET", "HEAD") or request.endpoint == "recommendations":
            conn().execute("BEGIN")
        if request.method in ("GET", "HEAD") and request.headers.get("X-FreeHour-Account") is not None:
            return account_conflict(current_user_id())

    @app.after_request
    def security_headers(resp):
        if request.path.startswith("/api/"):
            resp.cache_control.no_store = True
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; media-src 'self' " + VIDEO_CDN + "; "
            "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
            "object-src 'none'; base-uri 'self'; frame-ancestors 'none'")
        return resp

    def error(message, status=400):
        return jsonify({"error": message}), status

    def body():
        if not request.get_data():
            return {}
        try:
            data = request.get_json(silent=True)
        except RecursionError as exc:
            raise BadRequest("JSON nesting is too deep") from exc
        if not isinstance(data, dict):
            raise BadRequest("Send a JSON object")
        return data

    def text_field(data, key):
        value = data.get(key, "")
        if not isinstance(value, str):
            raise BadRequest(f"{key} must be text")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise BadRequest(f"{key} must contain valid Unicode text") from exc
        return value

    def whole_number(value):
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value) if math.isfinite(value) and value.is_integer() else None
        if isinstance(value, str) and re.fullmatch(r"[+-]?\d{1,10}", value):
            return int(value)
        return None

    def current_user_id():
        return auth.user_id_for(conn(), request.cookies.get(COOKIE))

    def account_conflict(uid):
        # An older tab may keep displaying one account after another tab replaces its cookie.
        expected = request.headers.get("X-FreeHour-Account")
        if expected is not None and expected != str(uid):
            return jsonify({"code": "account_changed",
                            "error": "The account changed in another tab. Reload and try again."}), 409

    def login_required(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            c = conn()
            if not c.in_transaction:
                # Keep identity checks and read-modify-write changes in one transaction.
                c.execute("BEGIN IMMEDIATE")
            uid = current_user_id()
            if uid is None:
                return error("Please sign in", 401)
            if request.method in ("POST", "PUT", "DELETE"):
                conflict = account_conflict(uid)
                if conflict:
                    return conflict
            g.uid = uid
            response = app.make_response(view(*args, **kwargs))
            if response.status_code < 400:
                c.commit()
            else:
                c.rollback()
            return response
        return wrapper

    def with_session(payload, user_id, status=200):
        auth.end_session(conn(), request.cookies.get(COOKIE))
        token = auth.create_session(conn(), user_id)
        conn().commit()
        resp = jsonify(payload)
        resp.status_code = status
        resp.set_cookie(COOKIE, token, max_age=auth.SESSION_DAYS * 86400,
                        httponly=True, secure=request.is_secure, samesite="Lax")
        return resp

    # ------------------------------------------------------------ helpers
    def user_row(uid):
        return conn().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()

    def public_user(row):
        return {"id": row["id"], "username": row["username"], "onboarded": bool(row["onboarded"]),
                "personalised": bool(row["personalised"]), "prefs": json.loads(row["prefs"]),
                "demo": row["id"] == engine.demo_id}

    def profile(uid):
        c = conn()
        row = user_row(uid)
        if not row["personalised"]:
            return UserProfile(personalised=False)
        tags = {r["tag"]: r["weight"] for r in effective_tags(uid) if r["weight"] > 0}
        ratings = {r["activity_id"]: r["rating"] for r in c.execute(
            "SELECT activity_id, rating FROM ratings WHERE user_id = ?", (uid,))}
        feedback = {}
        for r in c.execute("SELECT activity_id, reaction, saved FROM reactions WHERE user_id = ?", (uid,)):
            if r["reaction"]:
                feedback[r["activity_id"]] = r["reaction"]
            elif r["saved"]:
                feedback[r["activity_id"]] = "save"
        return UserProfile(tag_weights=tags, ratings=ratings, feedback=feedback,
                           prefs=json.loads(row["prefs"]), personalised=bool(row["personalised"]))

    def states(uid):
        out = {}
        if uid is None:
            return out
        for r in conn().execute("SELECT activity_id, reaction, saved FROM reactions WHERE user_id = ?", (uid,)):
            out[r["activity_id"]] = {"reaction": r["reaction"], "saved": bool(r["saved"]), "rating": None}
        for r in conn().execute("SELECT activity_id, rating FROM ratings WHERE user_id = ?", (uid,)):
            out.setdefault(r["activity_id"], {"reaction": None, "saved": False})["rating"] = r["rating"]
        return out

    def model():
        if "model" not in g:
            g.model = engine.snapshot(conn())
        return g.model

    def stats_for(aid):
        rec = model()
        k = rec.features.index[aid]
        count = int(rec.rating_count[k])
        return {"ratings": count, "average": round(float(rec.average_rating[k]), 2) if count else None}

    def with_state(activity, st):
        empty = {"reaction": None, "saved": False, "rating": None}
        return {**activity, "state": st.get(activity["id"], empty), "stats": stats_for(activity["id"])}

    def effective_tags(uid):
        """Apply current feedback to selected weights, then clip the result once."""
        c = conn()
        stored = [dict(r) for r in c.execute(
            "SELECT tag, weight, source FROM user_tags WHERE user_id = ?", (uid,))]
        removed = {r["tag"] for r in stored if r["source"] == "removed"}
        # Legacy 'feedback' rows are inferred values, not user-selected baselines.
        tags = {r["tag"]: r for r in stored if r["source"] in ("quiz", "manual")}
        adjustments = [(r["activity_id"], TAG_STEP if r["reaction"] == "like" else -TAG_STEP)
                       for r in c.execute(
                           "SELECT activity_id, reaction FROM reactions WHERE user_id = ? AND reaction IS NOT NULL",
                           (uid,))]
        adjustments.extend((r["activity_id"], (r["rating"] - 3) * 0.05) for r in c.execute(
            "SELECT activity_id, rating FROM ratings WHERE user_id = ? AND source = 'user'", (uid,)))
        for aid, delta in adjustments:
            for tag in engine.by_id[aid]["tags"]:
                if tag not in removed:
                    entry = tags.setdefault(tag, {"tag": tag, "weight": 0.0, "source": "feedback"})
                    entry["weight"] += delta
        for entry in tags.values():
            entry["weight"] = round(min(1.0, max(0.0, entry["weight"])), 3)
        return sorted((r for r in tags.values() if r["weight"] > 0 or r["source"] != "feedback"),
                      key=lambda r: (-r["weight"], r["tag"]))

    def activity_or_404(aid):
        return engine.by_id.get(whole_number(aid))

    # ------------------------------------------------------------ pages
    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    def evaluation_results():
        metrics_file = RESULTS_DIR / "metrics.json"
        try:
            with metrics_file.open(encoding="utf-8") as source:
                raw = source.read()
        except FileNotFoundError:
            return None, [], RESULTS_DIR, "missing"
        except (OSError, UnicodeError):
            app.logger.warning("Could not read the offline evaluation", exc_info=True)
            return None, [], RESULTS_DIR, "unavailable"
        try:
            metrics = json.loads(raw)
            if not isinstance(metrics, dict):
                raise ValueError("Expected an evaluation object")
            # Flask and browsers disagree on non-finite floats. Reject such reports
            # here so the live dataset statistics can still be read as valid JSON.
            json.dumps(metrics, allow_nan=False, ensure_ascii=False).encode("utf-8")
            rows = metrics.get("algorithms", [])
            fields = ("precision@10", "recall@10", "ndcg@10", "hit_rate@10", "coverage", "diversity", "novelty")
            if not isinstance(rows, list) or any(
                not isinstance(row, dict) or not isinstance(row.get("name"), str)
                or any(row.get(field) is not None and type(row[field]) not in (int, float) for field in fields)
                for row in rows
            ):
                raise ValueError("Invalid evaluation comparison data")
            if rows and not any(row.get(field) is not None for row in rows for field in fields):
                raise ValueError("Evaluation contains no comparison metrics")
            directory = artifact_directory(RESULTS_DIR, metrics)
            # Historical reports store charts beside metrics.json, without a manifest.
            declared = metrics.get("charts", PUBLIC_CHARTS)
            if not isinstance(declared, (list, tuple)):
                raise ValueError("Invalid chart manifest")
            charts = [name for name in PUBLIC_CHARTS if name in declared and (directory / name).is_file()]
            return metrics, charts, directory, "ready"
        except (ValueError, RecursionError, OSError):
            app.logger.warning("The offline evaluation is incomplete or unreadable", exc_info=True)
            return None, [], RESULTS_DIR, "unavailable"

    @app.get("/insights/<name>")
    def insight_file(name):
        if name not in (*PUBLIC_CHARTS, "metrics.json"):
            return error("Not found", 404)
        metrics, charts, directory, _ = evaluation_results()
        if metrics is None:
            return error("Not found", 404)
        if name == "metrics.json":
            return jsonify(metrics)
        if name not in charts:
            return error("Not found", 404)
        return send_from_directory(directory, name)

    @app.get("/insights/<generation>/<name>")
    def archived_chart(generation, name):
        if name not in PUBLIC_CHARTS:
            return error("Not found", 404)
        # Published run directories are immutable. An open tab can finish fetching
        # its figures after a newer evaluation becomes current.
        try:
            directory = artifact_directory(RESULTS_DIR, {"artifact_directory": generation})
            with (directory / "metrics.json").open(encoding="utf-8") as source:
                report = json.load(source)
        except (ValueError, OSError, RecursionError):
            return error("Not found", 404)
        if (not isinstance(report, dict) or report.get("artifact_directory") != generation
                or not isinstance(report.get("charts"), list) or name not in report["charts"]):
            return error("Not found", 404)
        return send_from_directory(directory, name)

    # ------------------------------------------------------------ accounts
    @app.post("/api/register")
    def register():
        data = body()
        username, password = text_field(data, "username").strip(), text_field(data, "password")
        if not USERNAME_RE.match(username):
            return error("Username must be 3-20 letters, numbers or underscores")
        if len(password) < 8:
            return error("Password must be at least 8 characters")
        if username.lower() == db.DEMO_USERNAME:
            return error("That username is taken", 409)
        digest, salt = auth.hash_password(password)
        cur = conn().execute(
            "INSERT INTO users (username, password_hash, salt, personalised, created_at) VALUES (?, ?, ?, 0, ?) "
            "ON CONFLICT(username) DO NOTHING",
            (username, digest, salt, db.now()))
        if cur.rowcount == 0:
            return error("That username is taken", 409)
        return with_session({"user": public_user(user_row(cur.lastrowid))}, cur.lastrowid, 201)

    @app.post("/api/login")
    def login():
        data = body()
        username, password = text_field(data, "username").strip(), text_field(data, "password")
        c = conn()
        row = c.execute("SELECT * FROM users WHERE username = ? AND is_synthetic = 0", (username,)).fetchone()
        if row is None:
            # Keep the cost of a failed login comparable without storing unknown usernames.
            auth.hash_password(password, "00" * 16)
            return error("Wrong username or password", 401)
        if auth.is_locked(c, row["id"]):
            return error("Too many attempts. Please wait five minutes and try again.", 429)
        matches = auth.verify_password(password, row["password_hash"], row["salt"])
        # Hash outside the writer lock; a parallel failure or deletion may have completed.
        c.execute("BEGIN IMMEDIATE")
        row = user_row(row["id"])
        if row is None:
            return error("Wrong username or password", 401)
        if auth.is_locked(c, row["id"]):
            return error("Too many attempts. Please wait five minutes and try again.", 429)
        if not matches:
            auth.record_failure(c, row["id"])
            c.commit()
            return error("Wrong username or password", 401)
        auth.clear_failures(c, row["id"])
        return with_session({"user": public_user(row)}, row["id"])

    @app.post("/api/demo")
    def demo_login():
        conn().execute("BEGIN IMMEDIATE")
        row = user_row(engine.demo_id)
        if row is None:
            return error("The shared demo account is unavailable", 404)
        return with_session({"user": public_user(row)}, row["id"])

    @app.post("/api/logout")
    def logout():
        conn().execute("BEGIN IMMEDIATE")
        uid = current_user_id()
        if uid is not None:
            conflict = account_conflict(uid)
            if conflict:
                return conflict
        auth.end_session(conn(), request.cookies.get(COOKIE))
        conn().commit()
        resp = jsonify({"ok": True})
        resp.delete_cookie(COOKIE, secure=request.is_secure, httponly=True, samesite="Lax")
        return resp

    @app.get("/api/me")
    @login_required
    def me():
        return jsonify({"user": public_user(user_row(g.uid))})

    # ------------------------------------------------------------ metadata
    @app.get("/api/meta")
    def meta():
        now_ctx = Context.from_dict({})
        row = user_row(current_user_id())
        return jsonify({
            "version": __version__,
            "user": public_user(row) if row else None,
            "tag_groups": vocab["groups"],
            "categories": vocab["categories"],
            "quick_rate": [engine.by_id[i] for i in QUICK_RATE_IDS if i in engine.by_id],
            "defaults": {"season": now_ctx.season, "time_of_day": now_ctx.time_of_day},
        })

    @app.post("/api/onboarding")
    @login_required
    def onboarding():
        data = body()
        known = set(vocab["tags"])
        tags = data.get("tags", [])
        prefs = data.get("prefs", {})
        ratings = data.get("ratings", {})
        if not isinstance(tags, list) or any(not isinstance(t, str) for t in tags):
            return error("Tags must be a list of text values")
        if not isinstance(prefs, dict) or not isinstance(ratings, dict):
            return error("Preferences and ratings must be objects")
        if not isinstance(data.get("consent"), bool):
            return error("Choose whether to personalise before completing setup")
        if prefs.get("energy") is not None and (type(prefs["energy"]) is not int or prefs["energy"] not in (1, 2, 3)):
            return error("Preferred energy must be 1, 2 or 3")
        for key, allowed in (("setting", ("indoor", "outdoor", "any")),
                             ("budget", ("free", "low", "medium", "any"))):
            if key in prefs and (not isinstance(prefs[key], str) or prefs[key] not in allowed):
                return error(f"Unknown preferred {key}")
        tags = list(dict.fromkeys(tags))
        if any(tag not in known for tag in tags):
            return error("Choose interest tags from the current catalogue")
        if len(tags) > 15:
            return error("Choose up to 15 different interest tags")
        clean_ratings = {}
        for aid, value in ratings.items():
            activity = activity_or_404(aid)
            rating = whole_number(value)
            if activity is None or rating is None or not 1 <= rating <= 5:
                return error("Ratings must contain activity IDs and whole numbers from 1 to 5")
            clean_ratings[activity["id"]] = rating
        consent = data["consent"]
        if not consent and (tags or prefs or ratings):
            return error("Choose personalisation before submitting interests, preferences or ratings")
        clean_prefs = {
            "energy": prefs.get("energy") if prefs.get("energy") in (1, 2, 3) else None,
            "setting": prefs.get("setting") if prefs.get("setting") in ("indoor", "outdoor", "any") else "any",
            "budget": prefs.get("budget") if prefs.get("budget") in ("free", "low", "medium", "any") else "any",
        }
        c = conn()
        c.execute("UPDATE users SET personalised = ?, onboarded = 1, prefs = ? WHERE id = ?",
                  (int(consent), json.dumps(clean_prefs if consent else {}), g.uid))
        c.execute("DELETE FROM user_tags WHERE user_id = ?", (g.uid,))
        c.executemany("INSERT INTO user_tags VALUES (?, ?, 1.0, 'quiz')", [(g.uid, t) for t in tags])
        for aid, value in clean_ratings.items():
            c.execute("INSERT OR REPLACE INTO ratings VALUES (?, ?, ?, 'user', ?)",
                      (g.uid, aid, value, db.now()))
        return jsonify({"user": public_user(user_row(g.uid))})

    # ------------------------------------------------------------ activities
    @app.get("/api/activities")
    def activities():
        st = states(current_user_id())
        return jsonify({"activities": [with_state(a, st) for a in engine.activities]})

    @app.get("/api/activities/<int:aid>")
    def activity(aid):
        a = activity_or_404(aid)
        if a is None:
            return error("Activity not found", 404)
        return jsonify({"activity": with_state(a, states(current_user_id()))})

    @app.post("/api/recommendations")
    @login_required
    def recommendations():
        data = body()
        try:
            ctx = Context.from_dict(data.get("context"), strict=True)
        except ValueError as exc:
            return error(str(exc))
        exclude = data.get("exclude", [])
        if not isinstance(exclude, list):
            return error("Exclude must be a list of activity IDs")
        exclude = [whole_number(value) for value in exclude]
        if any(value is None or value < 1 or value not in engine.by_id for value in exclude):
            return error("Exclude must contain valid activity IDs")
        exclude = list(dict.fromkeys(exclude))
        result = model().recommend(profile(g.uid), ctx, n=6, exclude=exclude)
        st = states(g.uid)
        for item in result["items"]:
            item["activity"] = with_state(item["activity"], st)
        result["context"] = ctx.__dict__
        return jsonify(result)

    @app.post("/api/feedback")
    @login_required
    def feedback():
        data = body()
        a = activity_or_404(data.get("activity_id"))
        action = data.get("action")
        if a is None or action not in ("like", "unlike", "dislike", "undislike", "save", "unsave"):
            return error("Unknown activity or action")
        c = conn()
        row = c.execute("SELECT reaction, saved FROM reactions WHERE user_id = ? AND activity_id = ?",
                        (g.uid, a["id"])).fetchone()
        reaction, saved = (row["reaction"], row["saved"]) if row else (None, 0)
        if action == "like" and reaction != "like":
            reaction = "like"
        elif action == "dislike" and reaction != "dislike":
            reaction = "dislike"
        elif action == "unlike" and reaction == "like":
            reaction = None
        elif action == "undislike" and reaction == "dislike":
            reaction = None
        elif action in ("save", "unsave"):
            saved = 1 if action == "save" else 0
        if reaction or saved:
            c.execute("INSERT OR REPLACE INTO reactions VALUES (?, ?, ?, ?, ?)",
                      (g.uid, a["id"], reaction, saved, db.now()))
        else:
            c.execute("DELETE FROM reactions WHERE user_id = ? AND activity_id = ?", (g.uid, a["id"]))
        empty = {"reaction": None, "saved": False, "rating": None}
        return jsonify({"state": states(g.uid).get(a["id"], empty)})

    @app.post("/api/ratings")
    @login_required
    def rate():
        data = body()
        a = activity_or_404(data.get("activity_id"))
        value = whole_number(data.get("rating"))
        if a is None or value is None or not 1 <= value <= 5:
            return error("Rating must be a whole number from 1 to 5")
        c = conn()
        c.execute("INSERT OR REPLACE INTO ratings VALUES (?, ?, ?, 'user', ?)", (g.uid, a["id"], value, db.now()))
        count, average = c.execute("SELECT COUNT(*), AVG(rating) FROM ratings WHERE activity_id = ?",
                                   (a["id"],)).fetchone()
        return jsonify({"state": states(g.uid).get(a["id"]), "stats": {"ratings": count, "average": round(average, 2)}})

    @app.delete("/api/ratings/<int:aid>")
    @login_required
    def unrate(aid):
        if aid not in engine.by_id:
            return error("Activity not found", 404)
        c = conn()
        c.execute("DELETE FROM ratings WHERE user_id = ? AND activity_id = ?", (g.uid, aid))
        return jsonify({"ok": True})

    # ------------------------------------------------------------ profile and privacy
    def profile_response():
        c = conn()
        tags = [dict(r) for r in c.execute(
            "SELECT tag, weight, source FROM user_tags WHERE user_id = ? ORDER BY weight DESC, tag", (g.uid,))]
        st = states(g.uid)
        rated = [{"activity": engine.by_id[aid], "rating": s["rating"]} for aid, s in st.items() if s.get("rating")]
        return jsonify({
            "user": public_user(user_row(g.uid)),
            "tags": effective_tags(g.uid),
            "removed_tags": [t["tag"] for t in tags if t["source"] == "removed"],
            "saved": [with_state(engine.by_id[aid], st) for aid, s in st.items() if s["saved"]],
            "liked": [engine.by_id[aid] for aid, s in st.items() if s["reaction"] == "like"],
            "disliked": [engine.by_id[aid] for aid, s in st.items() if s["reaction"] == "dislike"],
            "rated": sorted(rated, key=lambda r: -r["rating"]),
        })

    @app.get("/api/profile")
    @login_required
    def get_profile():
        return profile_response()

    @app.put("/api/profile/tags")
    @login_required
    def put_tag():
        data = body()
        tag = data.get("tag")
        try:
            weight = data.get("weight", 1.0)
            if isinstance(weight, bool):
                raise ValueError
            weight = float(weight)
            if not math.isfinite(weight):
                raise ValueError
            weight = min(max(weight, 0.05), 1.0)
        except (TypeError, ValueError, OverflowError):
            return error("Tag weight must be a finite number")
        if not isinstance(tag, str) or tag not in vocab["tags"]:
            return error("Unknown tag")
        conn().execute("INSERT OR REPLACE INTO user_tags VALUES (?, ?, ?, 'manual')", (g.uid, tag, weight))
        return profile_response()

    @app.delete("/api/profile/tags/<tag>")
    @login_required
    def delete_tag(tag):
        if tag not in vocab["tags"]:
            return error("Unknown tag", 404)
        # Kept as 'removed' so that later feedback never silently re-adds it.
        conn().execute("INSERT OR REPLACE INTO user_tags VALUES (?, ?, 0, 'removed')", (g.uid, tag))
        return profile_response()

    @app.put("/api/profile/settings")
    @login_required
    def settings():
        data = body()
        if "personalised" in data:
            if not isinstance(data["personalised"], bool):
                return error("Personalised must be true or false")
            conn().execute("UPDATE users SET personalised = ? WHERE id = ?",
                           (1 if data["personalised"] else 0, g.uid))
        return jsonify({"user": public_user(user_row(g.uid))})

    @app.get("/api/profile/export")
    @login_required
    def export():
        c = conn()
        row = user_row(g.uid)
        payload = {
            "exported_at": db.now(),
            "account": {"id": g.uid, "username": row["username"], "created_at": row["created_at"],
                        "onboarded": bool(row["onboarded"]),
                        "personalised": bool(row["personalised"]), "preferences": json.loads(row["prefs"])},
            "interest_tags": [dict(r) for r in c.execute(
                "SELECT tag, weight, source FROM user_tags WHERE user_id = ?", (g.uid,))],
            "effective_interest_tags": effective_tags(g.uid),
            "ratings": [{"activity": engine.by_id[r["activity_id"]]["title"], "rating": r["rating"],
                         "date": r["created_at"]} for r in c.execute(
                "SELECT activity_id, rating, created_at FROM ratings WHERE user_id = ?", (g.uid,))],
            "reactions": [{"activity": engine.by_id[r["activity_id"]]["title"], "reaction": r["reaction"],
                           "saved": bool(r["saved"]), "date": r["updated_at"]} for r in c.execute(
                "SELECT activity_id, reaction, saved, updated_at FROM reactions WHERE user_id = ?", (g.uid,))],
            "note": "This export contains your profile and activity history. Authentication secrets are omitted.",
        }
        return Response(json.dumps(payload, indent=2, ensure_ascii=False), mimetype="application/json",
                        headers={"Content-Disposition": f"attachment; filename=freehour-{row['username']}.json"})

    @app.delete("/api/profile")
    @login_required
    def delete_account():
        if g.uid == engine.demo_id:
            return error("The shared demo account cannot be deleted", 403)
        if body().get("confirm") != "DELETE":
            return error('Send {"confirm": "DELETE"} to delete your account')
        c = conn()
        c.execute("DELETE FROM users WHERE id = ?", (g.uid,))  # foreign keys cascade to account-owned rows
        resp = jsonify({"deleted": True})
        resp.delete_cookie(COOKIE, secure=request.is_secure, httponly=True, samesite="Lax")
        return resp

    # ------------------------------------------------------------ insights
    @app.get("/api/insights")
    def insights():
        c = conn()
        dataset = summary(engine.activities, vocab)
        dataset["synthetic_users"] = c.execute("SELECT COUNT(*) FROM users WHERE is_synthetic = 1").fetchone()[0]
        dataset["real_users"] = c.execute(
            "SELECT COUNT(*) FROM users WHERE is_synthetic = 0 AND id IS NOT ?", (engine.demo_id,)).fetchone()[0]
        dataset["demo_users"] = c.execute(
            "SELECT COUNT(*) FROM users WHERE id = ?", (engine.demo_id,)).fetchone()[0]
        dataset["ratings"] = c.execute("SELECT COUNT(*) FROM ratings").fetchone()[0]
        dataset["real_ratings"] = c.execute(
            "SELECT COUNT(*) FROM ratings r JOIN users u ON u.id = r.user_id "
            "WHERE r.source = 'user' AND u.is_synthetic = 0 AND u.id IS NOT ?", (engine.demo_id,)).fetchone()[0]
        dataset["demo_ratings"] = c.execute(
            "SELECT COUNT(*) FROM ratings r JOIN users u ON u.id = r.user_id WHERE u.id = ?",
            (engine.demo_id,)).fetchone()[0]
        evaluation, charts, directory, status = evaluation_results()
        chart_base = "/insights/" if directory == RESULTS_DIR else f"/insights/{directory.name}/"
        return jsonify({"dataset": dataset, "evaluation": evaluation, "evaluation_status": status,
                        "charts": charts, "chart_base": chart_base})

    @app.errorhandler(BadRequest)
    def bad_request(exc):
        return error(exc.description)

    @app.errorhandler(RequestEntityTooLarge)
    def request_too_large(_exc):
        return error("Request body exceeds 64 KiB", 413)

    @app.errorhandler(sqlite3.OperationalError)
    def database_error(exc):
        code = getattr(exc, "sqlite_errorcode", 0) & 0xff
        if code in (5, 6) or str(exc) in ("database is locked", "database table is locked"):
            return jsonify({"error": "The database is busy. Please try again."}), 503, {"Retry-After": "1"}
        # Python 3.10 exposes SQLite error messages without sqlite_errorcode.
        if code == 14 or str(exc) == "unable to open database file":
            app.logger.error("FreeHour could not open its existing database", exc_info=True)
            return error("Storage is unavailable. Check that the application drive and database are accessible.", 503)
        app.logger.exception("Database operation failed")
        return error("Database operation failed", 500)

    @app.errorhandler(MethodNotAllowed)
    def method_not_allowed(exc):
        result = exc.get_response()  # Preserve the protocol's Allow header.
        result.set_data(app.json.dumps({"error": "This method is not supported for this URL"}))
        result.mimetype = "application/json"
        return result

    @app.errorhandler(InternalServerError)
    def server_error(exc):
        # Flask logs unexpected exceptions and passes their sanitized wrapper here.
        return error("The request could not be completed. Check the server log and try again.", 500)

    @app.errorhandler(404)
    def not_found(_e):
        return error("Not found", 404)

    return app
