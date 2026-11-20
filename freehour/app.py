"""FreeHour web application: a Flask REST API plus a single-page frontend.

Run with `python run.py` and open http://127.0.0.1:5000
"""
import json
import math
import re
from functools import wraps
from pathlib import Path

from flask import Flask, Response, g, jsonify, request, send_from_directory
from werkzeug.exceptions import BadRequest

from . import __version__, auth, db
from .catalogue import load_vocabulary, summary
from .recommender import Context, FreeHourRecommender, UserProfile

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parent
RESULTS_DIR = PROJECT_DIR / "evaluation" / "results"
COOKIE = "fh_session"
CSRF_HEADER = "X-FreeHour"            # custom header: browsers block it cross-site without CORS
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")
TAG_STEP = 0.1                        # how much a like/dislike moves each interest tag
VIDEO_CDN = "https://d8j0ntlcm91z4.cloudfront.net"   # MotionSites background videos (see CREDITS.md)
# Familiar activities used to bootstrap a new profile (one per category, chosen by the team).
QUICK_RATE_IDS = (1, 41, 61, 97, 79, 29, 115, 149)


class Engine:
    """Owns the recommender; collaborative data is refreshed whenever ratings change."""

    def __init__(self, db_path, vocab):
        conn = db.connect(db_path)
        self.activities = db.all_activities(conn)
        self.by_id = {a["id"]: a for a in self.activities}
        ratings = db.all_ratings(conn)
        conn.close()
        labels = {key: c["label"] for key, c in vocab["categories"].items()}
        self.recommender = FreeHourRecommender(self.activities, ratings, labels)

    def refresh(self, conn):
        self.recommender.update_ratings(db.all_ratings(conn))


def create_app(db_path=None, synthetic_users=300):
    app = Flask(__name__, static_folder=str(PACKAGE_DIR / "static"), static_url_path="/static")
    app.json.sort_keys = False
    app.json.ensure_ascii = False
    app.config["DB_PATH"] = str(db_path or PROJECT_DIR / "instance" / "freehour.db")
    db.init_db(app.config["DB_PATH"], synthetic_users)
    vocab = load_vocabulary()
    engine = Engine(app.config["DB_PATH"], vocab)
    app.extensions["freehour"] = engine

    # ------------------------------------------------------------ plumbing
    def conn():
        if "conn" not in g:
            g.conn = db.connect(app.config["DB_PATH"])
        return g.conn

    @app.teardown_appcontext
    def close_connection(_exc):
        c = g.pop("conn", None)
        if c is not None:
            c.close()

    @app.before_request
    def csrf_guard():
        if request.path.startswith("/api/") and request.method in ("POST", "PUT", "DELETE"):
            if request.headers.get(CSRF_HEADER) != "1":
                return error("Missing request header", 403)

    @app.after_request
    def security_headers(resp):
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
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise BadRequest("Send a JSON object")
        return data

    def text_field(data, key):
        value = data.get(key, "")
        if not isinstance(value, str):
            raise BadRequest(f"{key} must be text")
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

    def login_required(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            uid = current_user_id()
            if uid is None:
                return error("Please sign in", 401)
            g.uid = uid
            return view(*args, **kwargs)
        return wrapper

    def with_session(payload, user_id, status=200):
        token = auth.create_session(conn(), user_id)
        conn().commit()
        resp = jsonify(payload)
        resp.status_code = status
        resp.set_cookie(COOKIE, token, max_age=auth.SESSION_DAYS * 86400,
                        httponly=True, samesite="Lax")
        return resp

    # ------------------------------------------------------------ helpers
    def user_row(uid):
        return conn().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()

    def public_user(row):
        return {"id": row["id"], "username": row["username"], "onboarded": bool(row["onboarded"]),
                "personalised": bool(row["personalised"]), "prefs": json.loads(row["prefs"]),
                "demo": row["username"] == db.DEMO_USERNAME}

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

    def stats_for(aid):
        rec = engine.recommender
        k = rec.features.index[aid]
        count = int(rec.rating_count[k])
        return {"ratings": count, "average": round(float(rec.average_rating[k]), 2) if count else None}

    def with_state(activity, st):
        empty = {"reaction": None, "saved": False, "rating": None}
        return {**activity, "state": st.get(activity["id"], empty), "stats": stats_for(activity["id"])}

    def effective_tags(uid):
        """Derive feedback from current choices; never clamp away the stored baseline."""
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

    @app.get("/insights/<path:name>")
    def insight_file(name):
        if not name.endswith((".png", ".json")):
            return error("Not found", 404)
        return send_from_directory(RESULTS_DIR, name)

    # ------------------------------------------------------------ accounts
    @app.post("/api/register")
    def register():
        data = body()
        username, password = text_field(data, "username").strip(), text_field(data, "password")
        if not USERNAME_RE.match(username):
            return error("Username must be 3-20 letters, numbers or underscores")
        if len(password) < 8:
            return error("Password must be at least 8 characters")
        if conn().execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            return error("That username is taken", 409)
        digest, salt = auth.hash_password(password)
        cur = conn().execute(
            "INSERT INTO users (username, password_hash, salt, created_at) VALUES (?, ?, ?, ?)",
            (username, digest, salt, db.now()))
        return with_session({"user": public_user(user_row(cur.lastrowid))}, cur.lastrowid, 201)

    @app.post("/api/login")
    def login():
        data = body()
        username, password = text_field(data, "username").strip(), text_field(data, "password")
        if auth.is_locked(username):
            return error("Too many attempts. Please wait five minutes and try again.", 429)
        row = conn().execute("SELECT * FROM users WHERE username = ? AND is_synthetic = 0",
                             (username,)).fetchone()
        if row is None or not auth.verify_password(password, row["password_hash"], row["salt"]):
            auth.record_failure(username)
            return error("Wrong username or password", 401)
        auth.clear_failures(username)
        return with_session({"user": public_user(row)}, row["id"])

    @app.post("/api/demo")
    def demo_login():
        row = conn().execute("SELECT * FROM users WHERE username = ?", (db.DEMO_USERNAME,)).fetchone()
        if row is None:
            return error("The demo account has been deleted", 404)
        return with_session({"user": public_user(row)}, row["id"])

    @app.post("/api/logout")
    def logout():
        auth.end_session(conn(), request.cookies.get(COOKIE))
        conn().commit()
        resp = jsonify({"ok": True})
        resp.delete_cookie(COOKIE)
        return resp

    @app.get("/api/me")
    @login_required
    def me():
        return jsonify({"user": public_user(user_row(g.uid))})

    # ------------------------------------------------------------ metadata
    @app.get("/api/meta")
    def meta():
        now_ctx = Context.from_dict({})
        return jsonify({
            "version": __version__,
            "tag_groups": vocab["groups"],
            "categories": vocab["categories"],
            "quick_rate": [engine.by_id[i] for i in QUICK_RATE_IDS],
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
        if "consent" in data and not isinstance(data["consent"], bool):
            return error("Consent must be true or false")
        if prefs.get("energy") is not None and (type(prefs["energy"]) is not int or prefs["energy"] not in (1, 2, 3)):
            return error("Preferred energy must be 1, 2 or 3")
        for key, allowed in (("setting", ("indoor", "outdoor", "any")),
                             ("budget", ("free", "low", "medium", "any"))):
            if key in prefs and (not isinstance(prefs[key], str) or prefs[key] not in allowed):
                return error(f"Unknown preferred {key}")
        tags = list(dict.fromkeys(t for t in tags if t in known))[:15]
        clean_ratings = {}
        for aid, value in ratings.items():
            activity = activity_or_404(aid)
            rating = whole_number(value)
            if activity is None or rating is None or not 1 <= rating <= 5:
                return error("Ratings must contain activity IDs and whole numbers from 1 to 5")
            clean_ratings[activity["id"]] = rating
        clean_prefs = {
            "energy": prefs.get("energy") if prefs.get("energy") in (1, 2, 3) else None,
            "setting": prefs.get("setting") if prefs.get("setting") in ("indoor", "outdoor", "any") else "any",
            "budget": prefs.get("budget") if prefs.get("budget") in ("free", "low", "medium", "any") else "any",
        }
        c = conn()
        c.execute("UPDATE users SET personalised = ?, onboarded = 1, prefs = ? WHERE id = ?",
                  (1 if data.get("consent") else 0, json.dumps(clean_prefs), g.uid))
        c.execute("DELETE FROM user_tags WHERE user_id = ?", (g.uid,))
        c.executemany("INSERT INTO user_tags VALUES (?, ?, 1.0, 'quiz')", [(g.uid, t) for t in tags])
        for aid, value in clean_ratings.items():
            c.execute("INSERT OR REPLACE INTO ratings VALUES (?, ?, ?, 'user', ?)",
                      (g.uid, aid, value, db.now()))
        c.commit()
        engine.refresh(c)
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
        result = engine.recommender.recommend(profile(g.uid), ctx, n=6, exclude=exclude)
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
        c.execute("INSERT OR REPLACE INTO reactions VALUES (?, ?, ?, ?, ?)",
                  (g.uid, a["id"], reaction, saved, db.now()))
        c.commit()
        return jsonify({"state": states(g.uid).get(a["id"])})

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
        c.commit()
        engine.refresh(c)
        return jsonify({"state": states(g.uid).get(a["id"]), "stats": stats_for(a["id"])})

    @app.delete("/api/ratings/<int:aid>")
    @login_required
    def unrate(aid):
        c = conn()
        c.execute("DELETE FROM ratings WHERE user_id = ? AND activity_id = ?", (g.uid, aid))
        c.commit()
        engine.refresh(c)
        return jsonify({"ok": True})

    # ------------------------------------------------------------ profile and privacy
    @app.get("/api/profile")
    @login_required
    def get_profile():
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
        conn().commit()
        return get_profile()

    @app.delete("/api/profile/tags/<tag>")
    @login_required
    def delete_tag(tag):
        # Kept as 'removed' so that later feedback never silently re-adds it.
        conn().execute("INSERT OR REPLACE INTO user_tags VALUES (?, ?, 0, 'removed')", (g.uid, tag))
        conn().commit()
        return get_profile()

    @app.put("/api/profile/settings")
    @login_required
    def settings():
        data = body()
        if "personalised" in data:
            if not isinstance(data["personalised"], bool):
                return error("Personalised must be true or false")
            conn().execute("UPDATE users SET personalised = ? WHERE id = ?",
                           (1 if data["personalised"] else 0, g.uid))
        conn().commit()
        return jsonify({"user": public_user(user_row(g.uid))})

    @app.get("/api/profile/export")
    @login_required
    def export():
        c = conn()
        row = user_row(g.uid)
        payload = {
            "exported_at": db.now(),
            "account": {"username": row["username"], "created_at": row["created_at"],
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
            "note": "This is all the personal data FreeHour holds about you. Passwords are stored only as salted hashes.",
        }
        return Response(json.dumps(payload, indent=2, ensure_ascii=False), mimetype="application/json",
                        headers={"Content-Disposition": f"attachment; filename=freehour-{row['username']}.json"})

    @app.delete("/api/profile")
    @login_required
    def delete_account():
        if body().get("confirm") != "DELETE":
            return error('Send {"confirm": "DELETE"} to delete your account')
        c = conn()
        c.execute("DELETE FROM users WHERE id = ?", (g.uid,))     # cascades to every table
        c.commit()
        engine.refresh(c)
        resp = jsonify({"deleted": True})
        resp.delete_cookie(COOKIE)
        return resp

    # ------------------------------------------------------------ insights
    @app.get("/api/insights")
    def insights():
        c = conn()
        dataset = summary(engine.activities, vocab)
        dataset["synthetic_users"] = c.execute("SELECT COUNT(*) FROM users WHERE is_synthetic = 1").fetchone()[0]
        dataset["real_users"] = c.execute(
            "SELECT COUNT(*) FROM users WHERE is_synthetic = 0 AND username != ?", (db.DEMO_USERNAME,)).fetchone()[0]
        dataset["demo_users"] = c.execute(
            "SELECT COUNT(*) FROM users WHERE username = ?", (db.DEMO_USERNAME,)).fetchone()[0]
        dataset["ratings"] = c.execute("SELECT COUNT(*) FROM ratings").fetchone()[0]
        dataset["real_ratings"] = c.execute(
            "SELECT COUNT(*) FROM ratings r JOIN users u ON u.id = r.user_id "
            "WHERE r.source = 'user' AND u.is_synthetic = 0 AND u.username != ?", (db.DEMO_USERNAME,)).fetchone()[0]
        dataset["demo_ratings"] = c.execute(
            "SELECT COUNT(*) FROM ratings r JOIN users u ON u.id = r.user_id WHERE u.username = ?",
            (db.DEMO_USERNAME,)).fetchone()[0]
        metrics_file = RESULTS_DIR / "metrics.json"
        evaluation = json.loads(metrics_file.read_text(encoding="utf-8")) if metrics_file.exists() else None
        charts = sorted(p.name for p in RESULTS_DIR.glob("*.png")) if RESULTS_DIR.exists() else []
        return jsonify({"dataset": dataset, "evaluation": evaluation, "charts": charts})

    @app.errorhandler(BadRequest)
    def bad_request(exc):
        return error(exc.description)

    @app.errorhandler(404)
    def not_found(_e):
        if request.path.startswith("/api/"):
            return error("Not found", 404)
        return send_from_directory(app.static_folder, "index.html")

    return app
