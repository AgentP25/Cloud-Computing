"""The admin login and the data status page's API.

The login is kept in a signed cookie, not on the server, so any web server behind the load
balancer accepts it, as long as they all have the same SECRET_KEY.
"""
import hmac
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, jsonify, request, session
from werkzeug.security import check_password_hash

import database as db

sys.path.append(str(db.ROOT / "backend" / "processing"))

import storage  # noqa: E402  (where the collector's manifest is: a local folder or S3)

log = logging.getLogger("pricetracker")
admin = Blueprint("admin", __name__)

FAILED_LOGIN_DELAY = 1  # seconds; slows down password guessing
MONTH_FIELDS = ("status", "rows", "max_date", "downloaded_at", "raw_deleted", "processed_at")


def configure(app):
    """Set up the session cookie. Call once, when the app is made."""
    app.secret_key = os.environ.get("SECRET_KEY") or None
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # TODO(AWS): set SESSION_COOKIE_SECURE=true once the site uses HTTPS.
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "").strip().lower() == "true",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        SESSION_REFRESH_EACH_REQUEST=False,  # 8 hours after logging in, however busy
    )


def login_is_set_up():
    return bool(current_app.secret_key and os.environ.get("ADMIN_PASSWORD_HASH"))


def logged_in():
    return login_is_set_up() and session.get("admin") is True


@admin.after_request
def never_cache(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@admin.post("/api/login")
def login():
    if not login_is_set_up():
        return jsonify({"error": "Admin login is switched off: SECRET_KEY and ADMIN_PASSWORD_HASH "
                                 "are not both set on the server."}), 503
    # Only JSON is read, so a form on another website cannot log anyone in.
    sent = request.get_json(silent=True)
    sent = sent if isinstance(sent, dict) else {}
    username, password = str(sent.get("username", "")), str(sent.get("password", ""))

    right_name = hmac.compare_digest(username.encode(), (os.environ.get("ADMIN_USERNAME") or "admin").encode())
    # Checked even when the name is wrong, so both mistakes take the same time.
    right_password = check_password_hash(os.environ["ADMIN_PASSWORD_HASH"], password)
    if not (right_name and right_password):
        # What was typed is not logged: a password can end up in the wrong box.
        log.warning("failed admin login from %s", request.remote_addr)
        time.sleep(FAILED_LOGIN_DELAY)
        return jsonify({"error": "Wrong user name or password."}), 401

    session.clear()
    session.permanent = True
    session["admin"] = True
    log.info("admin logged in from %s", request.remote_addr)
    return jsonify({"logged_in": True})


@admin.post("/api/logout")
def logout():
    if current_app.secret_key:  # without one there is no session to clear
        session.clear()
    return jsonify({"logged_in": False})


@admin.get("/api/me")
def me():
    return jsonify({"logged_in": logged_in()})


def raw_folder():
    """Where the raw files are when they are on this computer."""
    return db.ROOT / os.environ.get("PC_LOCAL_DIR", "./data") / storage.raw_prefix()


def ingest_state():
    """The last ingest asked for on the admin page: {} if none."""
    folder = raw_folder()
    request_note = storage.read_json(folder, storage.INGEST_REQUEST)
    status = storage.read_json(folder, storage.INGEST_STATUS)
    if request_note.get("requested_at") != status.get("requested_at"):
        return {"requested_at": request_note.get("requested_at")}  # still waiting for the worker
    return status


@admin.post("/api/admin/ingest")
def request_ingest():
    """Leave a note for the worker. The website itself never collects or loads anything."""
    if not logged_in():
        return jsonify({"error": "Please log in."}), 401
    try:
        state = ingest_state()
        if not state.get("requested_at") or state.get("finished_at"):
            state = {"requested_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")}
            storage.write_json(raw_folder(), storage.INGEST_REQUEST, state)
    except (Exception, SystemExit) as error:
        log.error("could not ask for an ingest: %s", type(error).__name__)
        return jsonify({"error": "The request could not be saved."}), 500
    return jsonify(state), 202


def read_manifest():
    """The collector's manifest, or None if it cannot be read."""
    folder = raw_folder()
    try:
        return storage.read_manifest(folder)
    except (Exception, SystemExit) as error:  # SystemExit: S3_BUCKET is not set
        log.error("could not read the manifest: %s", type(error).__name__)
        return None


def status_report(last_updated, rows_per_month, instance):
    """Everything the status page shows, apart from what only the database knows."""
    manifest = read_manifest()
    found = manifest or {}
    months = {month: {field: entry.get(field) for field in MONTH_FIELDS}
              for month, entry in found.get("months", {}).items()}
    try:
        ingest = ingest_state()
    except (Exception, SystemExit) as error:
        log.error("could not read the ingest request: %s", type(error).__name__)
        ingest = {}
    return {
        "ingest": ingest,
        "last_updated": last_updated,
        "database_rows": rows_per_month,
        "manifest_readable": manifest is not None,
        "months": months,
        "last_collector_run": found.get("last_run"),
        "last_pipeline_run": found.get("last_pipeline_run"),
        "instance": instance,
    }
