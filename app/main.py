"""Web app + scheduler for the AutoCompress container."""
import hmac
import json
import os
import re
import secrets
import threading
import time
from datetime import timedelta

from flask import Flask, jsonify, redirect, request, send_from_directory, session

import mounts
import updates as upd
import settings
from engine import Engine

CONFIG_DIR = settings.CONFIG_DIR
os.makedirs(CONFIG_DIR, exist_ok=True)

def install_rar_key():
    """A RAR license key (rarreg.key) in the app data folder is copied to where RAR looks for it."""
    src = os.path.join(CONFIG_DIR, "rarreg.key")
    if os.path.isfile(src):
        try:
            import shutil
            shutil.copyfile(src, "/etc/rarreg.key")
            print("[rar] license key found in the app data folder and installed", flush=True)
        except OSError as e:
            print(f"[rar] could not install {src}: {e}", flush=True)


install_rar_key()
engine = Engine(os.path.join(CONFIG_DIR, "logs"), os.path.join(CONFIG_DIR, "history.json"))
app = Flask(__name__, static_folder="static", static_url_path="/static")

# ---------------------------------------------------------------- login
# Set UI_PASSWORD to require a login. An empty UI_USERNAME falls back to "admin".
BUILD = {"number": os.environ.get("BUILD_NUMBER") or "dev", "sha": (os.environ.get("BUILD_SHA") or "")[:7],
         "date": os.environ.get("BUILD_DATE") or ""}
print(f"[build] AutoCompress build {BUILD['number']}" + (f" ({BUILD['sha']}, {BUILD['date']})" if BUILD["sha"] else ""),
      flush=True)
UI_USER = (os.environ.get("UI_USERNAME") or "admin").strip()
UI_PASS = os.environ.get("UI_PASSWORD", "")
AUTH_ON = bool(UI_PASS)


def _secret_key():
    """Session signing key, kept in the app data folder so logins survive a restart."""
    path = os.path.join(CONFIG_DIR, "secret.key")
    try:
        with open(path) as f:
            key = f.read().strip()
        if key:
            return key
    except OSError:
        pass
    key = secrets.token_hex(32)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(key)
    except OSError:
        pass
    return key


app.secret_key = _secret_key()
app.config.update(SESSION_COOKIE_NAME="autocompress_session", SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SAMESITE="Lax", PERMANENT_SESSION_LIFETIME=timedelta(days=30))
print(f"[auth] login required, user '{UI_USER}'" if AUTH_ON
      else "[auth] UI_PASSWORD not set - the web UI is open to anyone who can reach it", flush=True)

_fails = {}   # ip -> timestamps of recent failed logins (form and basic auth share this counter)
_fails_lock = threading.Lock()
LOCK_FAILS, LOCK_WINDOW = 8, 300


def _recent(ip, now):
    """Failures from this ip inside the window; forget every address that has none left."""
    for k in [k for k, v in _fails.items() if not v or now - v[-1] >= LOCK_WINDOW]:
        del _fails[k]
    if ip in _fails:
        _fails[ip] = [t for t in _fails[ip] if now - t < LOCK_WINDOW]
    return len(_fails.get(ip, ()))


def _locked(ip):
    with _fails_lock:
        return _recent(ip, time.time()) >= LOCK_FAILS


def _note_fail(ip):
    with _fails_lock:
        now = time.time()
        _recent(ip, now)
        _fails.setdefault(ip, []).append(now)


def _clean_user(name):
    """A user name that is safe to put in one log line (no newlines or other control characters)."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", "?", name or "")[:40]


def session_mark():
    """What a signed-in browser carries. It depends on the user name and password, so changing either signs
    everyone out (the key in /data/secret.key stays the same across restarts, so a plain "yes" didn't)."""
    return hmac.new(app.secret_key.encode(), f"{UI_USER.lower()}\0{UI_PASS}".encode(), "sha256").hexdigest()


def signed_in():
    return hmac.compare_digest(str(session.get("ok") or ""), session_mark())


def creds_ok(user, password):
    return (hmac.compare_digest((user or "").strip().lower().encode(), UI_USER.lower().encode())
            and hmac.compare_digest((password or "").encode(), UI_PASS.encode()))


LOOPBACK = ("127.0.0.1", "::1")


def client_ip():
    """The address a request came from, for the failed-login lockout and the log.
    Tailscale Serve/Funnel (Unraid's per-container "Use Tailscale") proxies from inside the container,
    so every visitor arrives as 127.0.0.1; it then passes the real address in X-Forwarded-For. Only a
    loopback peer can be such a proxy here (LAN clients come in through Docker's bridge), so the header
    is trusted only then, and its last entry (the one the proxy added) is used."""
    peer = request.remote_addr or "?"
    if peer in LOOPBACK:
        fwd = [p.strip() for p in request.headers.get("X-Forwarded-For", "").split(",") if p.strip()]
        if fwd:
            return fwd[-1][:64]
    return peer


@app.before_request
def require_login():
    if not AUTH_ON or request.path in ("/health", "/login", "/static/theme.js", "/static/styles.css", "/api/ui/look"):
        return None
    if signed_in():
        return None
    a = request.authorization                     # scripts may still send HTTP basic auth
    if a:
        ip = client_ip()
        if _locked(ip):
            print(f"[auth] basic auth blocked (too many failures) from {ip}", flush=True)
            return jsonify(error="Too many failed logins - try again in a few minutes", login=True), 429
        if creds_ok(a.username, a.password):
            return None
        _note_fail(ip)
        print(f"[auth] failed basic auth for user '{_clean_user(a.username)}' from {ip}", flush=True)
    if request.path.startswith("/api/"):
        return jsonify(error="Login required", login=True), 401
    return redirect("/login")


@app.route("/login", methods=["GET", "POST"])
def login():
    if not AUTH_ON:
        return redirect("/")
    if request.method == "POST":
        ip = client_ip()
        if _locked(ip):
            print(f"[auth] login blocked (too many failures) from {ip}", flush=True)
            return redirect("/login?e=locked")
        if creds_ok(request.form.get("username"), request.form.get("password")):
            session.clear()
            session.permanent = True
            session["ok"] = session_mark()
            return redirect("/")
        _note_fail(ip)
        print(f"[auth] failed login for user '{_clean_user(request.form.get('username'))}' from {ip}", flush=True)
        return redirect("/login?e=bad")
    if signed_in():
        return redirect("/")
    return send_from_directory(app.static_folder, "login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")


@app.after_request
def no_cache(resp):
    # other websites can't show the pages in a frame (where they could trick someone into pressing a button)
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    if request.path.startswith("/api/") or request.path in ("/", "/login"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------- scheduler
class Scheduler(threading.Thread):
    """Starts a scan every N minutes (counted from the end of the previous one)."""

    def __init__(self):
        super().__init__(daemon=True)
        self.started = time.time()
        self.last_start = None
        self.next_run = None
        self._start_run_done = False

    def run(self):
        while True:
            try:
                self.tick()
            except Exception as e:  # noqa: BLE001 - never let the scheduler die
                engine.log("error", f"Scheduler error: {e}")
            time.sleep(2)

    def tick(self):
        if engine.running:
            self.next_run = None
            return
        cfg = settings.load()
        if not cfg["schedule_enabled"] or not cfg["sources"]:
            self.next_run = None
            return
        # The interval counts from the end of the last scan (scheduled or manual). Take that time
        # from the engine itself: a scan of empty folders can start and finish between two ticks,
        # so watching for "running" would miss it and start the next scan at once (a scan loop).
        finished = engine.status.get("finished_at") or 0
        last = max(self.started, finished, self.last_start or 0)
        if cfg["run_on_start"] and not self._start_run_done and not finished:
            self.next_run = self.started
        else:
            self.next_run = last + cfg["interval_minutes"] * 60
        if time.time() >= self.next_run:
            self._start_run_done = True
            self.last_start = time.time()
            engine.start(cfg, trigger="schedule")


scheduler = Scheduler()
if not os.environ.get("NO_SCHEDULER"):
    scheduler.start()

# Newer builds on GitHub and their notes ("What's New"). The image carries CHANGELOG.md next to the app.
_here = os.path.dirname(os.path.abspath(__file__))
UPDATES_SWITCH = upd.Switch(os.path.join(CONFIG_DIR, "updates.json"))
updates = upd.Updates("AutoCompress", "rcodehub/AutoCompress", BUILD["number"], UPDATES_SWITCH,
                      next((c for c in (os.path.join(_here, "CHANGELOG.md"), os.path.join(_here, "..", "CHANGELOG.md"))
                            if os.path.isfile(c)), ""))
if not os.environ.get("NO_SCHEDULER"):
    updates.start()


# ---------------------------------------------------------------- pages / API
@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/health")
def health():
    return jsonify(ok=True, build=BUILD["number"])


@app.route("/api/updates", methods=["GET", "POST"])
def api_updates():
    """GET: what is known about newer builds. POST {"enabled": bool} switches the automatic check,
    {"check": true} asks GitHub now."""
    if request.method == "POST":
        data, err = json_body()
        if err:
            return err
        if "enabled" in data:
            if not isinstance(data["enabled"], bool):
                return jsonify(ok=False, error="enabled must be true or false."), 400
            try:
                UPDATES_SWITCH.set(data["enabled"])
            except OSError as e:
                return jsonify(ok=False, error=f"Could not save the setting: {e.strerror or e}"), 500
        if data.get("check") is True:
            updates.check()
    return jsonify(updates.state())


@app.route("/api/status")
def api_status():
    cfg = settings.load()
    return jsonify(
        engine=engine.snapshot(),
        schedule={"enabled": cfg["schedule_enabled"], "interval": cfg["interval_minutes"],
                  "next_run": scheduler.next_run},
        build=BUILD,
        now=time.time(),
    )


@app.route("/api/log")
def api_log():
    after = request.args.get("after", 0, type=int)
    entries = engine.log_since(after)
    return jsonify(entries=entries, last=engine.log_seq, cleared=engine.log_cleared)


UI_PATH = os.path.join(CONFIG_DIR, "ui.json")
UI_DEFAULTS = {"theme": "default", "radius": 10, "density": "comfortable", "font": "", "shadow": "none",
               "width": "wide", "mode": "auto", "style": "classic"}
UI_CHOICES = {"density": ("compact", "comfortable", "spacious"), "font": ("", "system", "rounded", "serif", "mono"),
              "shadow": ("none", "soft", "strong"), "width": ("standard", "wide", "full"),
              "mode": ("auto", "light", "dark"), "style": ("classic", "console", "cockpit", "editorial")}
UI_THEMES = ("default", "unraid", "midnight", "nord", "dracula", "solarized", "forest", "rose", "glass",
             "contrast", "terminal")


def json_body():
    """The JSON object sent by the browser: (dict, None), or (None, 400 response) when it is anything else."""
    body = request.get_json(silent=True)
    if isinstance(body, dict):
        return body, None
    if body is None and not request.get_data().strip():      # an empty or whitespace-only body counts as {}
        return {}, None
    return None, (jsonify(ok=False, error="The request body must be a JSON object"), 400)


def load_ui():
    try:
        with open(UI_PATH) as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    return clean_ui(data if isinstance(data, dict) else {})


def clean_ui(data):
    out = dict(UI_DEFAULTS)
    for k, choices in UI_CHOICES.items():
        if data.get(k) in choices:
            out[k] = data[k]
    if data.get("theme") in UI_THEMES:
        out["theme"] = data["theme"]
    try:
        out["radius"] = max(0, min(24, int(data.get("radius", out["radius"]))))
    except (TypeError, ValueError):
        pass
    return out


@app.route("/api/ui", methods=["GET", "POST"])
def api_ui():
    """Look and feel (theme, corners, density, font, shadows, page width, default light/dark mode)."""
    if request.method == "POST":
        body, bad = json_body()
        if bad:
            return bad
        ui = clean_ui({**load_ui(), **body})
        try:
            tmp = UI_PATH + ".tmp"
            with open(tmp, "w") as f:
                json.dump(ui, f, indent=2)
            os.replace(tmp, UI_PATH)
        except OSError as e:
            return jsonify(error=f"Could not save the look: {e}"), 500
        return jsonify(ok=True, ui=ui)
    return jsonify(ui=load_ui())


@app.route("/api/ui/look")
def api_ui_look():
    """The saved look only (cosmetic, no secrets). Open without a login so the login page can match the app."""
    return jsonify(ui=load_ui())


@app.route("/api/stats")
def api_stats():
    return jsonify(stats=engine.stats.snapshot(), now=time.time())


@app.route("/api/stats/reset", methods=["POST"])
def api_stats_reset():
    engine.stats.reset()
    engine.log("info", "Statistics were reset")
    return jsonify(ok=True)


@app.route("/api/log/clear", methods=["POST"])
def api_log_clear():
    engine.clear_log()
    return jsonify(ok=True)


@app.route("/api/settings", methods=["GET", "POST"])
def api_settings():
    if request.method == "POST":
        data, bad = json_body()
        if bad:
            return bad
        clean, errors = settings.save(data, settings.mapped_roots())
        if errors:
            return jsonify(ok=False, errors=errors), 400
        return jsonify(ok=True, settings=settings.public(clean))
    cfg, problems, source = settings.load_with_report()
    mnt = mounts.list_mounts(CONFIG_DIR)
    storage = dict(settings.storage_info(), source=source,
                   config_mapped=any(m["config"] for m in mnt))
    return jsonify(
        settings=settings.public(cfg),
        problems=problems,
        storage=storage,
        tools=engine.tools,
        choices={"levels": settings.LEVELS, "dictionaries": settings.DICTIONARIES},
        sources_info={p: mounts.path_info(p, mnt) for p in cfg["sources"]},
        move_info=mounts.path_info(cfg["move_dir"], mnt) if cfg["move_dir"] else None,
        output_info=mounts.path_info(cfg["output_dir"], mnt) if cfg["output_dir"] else None,
        recycle_problems=[f"{p}: {why}" for p in cfg["sources"]
                          for why in [mounts.recycle_target(os.path.join(p, "x"), mnt)[1]] if why],
        auth_enabled=AUTH_ON,
    )


@app.route("/api/mounts")
def api_mounts():
    """Folders mapped into the container (container paths), for the Settings page."""
    return jsonify(mounts=mounts.list_mounts(CONFIG_DIR), config_dir=CONFIG_DIR)


def recycle_report(path, mnt):
    """Where the Recycle Bin for `path` is, on the server and in the container, and what is in it."""
    root, why = mounts.recycle_root(os.path.join(path, "x"), mnt)
    out = {"source": path, "ok": not why, "why": why, "bin": root, "host": None, "exists": False, "items": None}
    if root:
        out["host"] = mounts.path_info(root, mnt)["host"]
        try:
            with os.scandir(root) as it:
                out["items"] = sum(1 for _ in it)
            out["exists"] = True
        except OSError:
            pass
    return out


@app.route("/api/recycle")
def api_recycle():
    path = os.path.normpath(request.args.get("path") or "/")
    return jsonify(info=recycle_report(path, mounts.list_mounts(CONFIG_DIR)))


@app.route("/api/destinations")
def api_destinations():
    """Where the original folders and the archives go with the saved settings (for the Status page)."""
    cfg = settings.load()
    mnt = mounts.list_mounts(CONFIG_DIR)
    out = []
    for p in cfg["sources"]:
        item = {"source": p, "archives": engine.out_dir_for(p, cfg)}
        item["archives_host"] = mounts.path_info(item["archives"], mnt)["host"]
        if cfg["source_action"] == "recycle":
            item["recycle"] = recycle_report(p, mnt)
        elif cfg["source_action"] == "move" and cfg["move_dir"]:
            dest = os.path.join(cfg["move_dir"], os.path.basename(p.rstrip("/")) or "root")
            item["move"] = {"path": dest, "host": mounts.path_info(dest, mnt)["host"]}
        out.append(item)
    return jsonify(action=cfg["source_action"], items=out)


@app.route("/api/pathinfo")
def api_pathinfo():
    """Live check of a typed path, so the page can warn before saving."""
    p = os.path.normpath(request.args.get("path") or "/")
    return jsonify(info=mounts.path_info(p, mounts.list_mounts(CONFIG_DIR)))


@app.route("/api/run", methods=["POST"])
def api_run():
    body, bad = json_body()
    if bad:
        return bad
    cfg = settings.load()
    if not cfg["sources"]:
        return jsonify(ok=False, error="Add at least one source folder in Settings first."), 400
    if engine.running:
        return jsonify(ok=False, error="A scan is already running."), 409
    engine.start(cfg, trigger="manual", dry_run=bool(body.get("dry_run")), verify_only=bool(body.get("verify")))
    return jsonify(ok=True)


@app.route("/api/run-folder", methods=["POST"])
def api_run_folder():
    """One-off job: compress a single folder (or each sub-folder of it) now, whatever the configured source
    folders and schedule say. Uses the saved compression settings; the folder action and the output folder
    can be overridden for this run only."""
    body, bad = json_body()
    if bad:
        return bad
    path = os.path.normpath(str(body.get("path") or ""))
    mode = body.get("mode") if body.get("mode") in ("folder", "children") else "auto"
    if not os.path.isabs(path) or not os.path.isdir(path):
        return jsonify(ok=False, error="Choose an existing folder (a path inside the container)."), 400
    if settings._within(path, settings.CONFIG_DIR):
        return jsonify(ok=False, error="That is the app data folder - choose a folder such as /source."), 400
    if not mounts.inside_roots(path, mounts.browse_roots(CONFIG_DIR)):
        return jsonify(ok=False, error="Choose a folder inside one of the folders mapped into the container."), 400
    if engine.running:
        return jsonify(ok=False, error="A scan is already running. Wait for it to finish or stop it first."), 409
    cfg = settings.load()
    if mode == "auto":                    # look inside: sub-folders are compressed one by one, a folder without any as a whole
        mode = engine.oneoff_mode(path, cfg)
    action = str(body.get("source_action") or "")
    if action:
        cfg["source_action"] = action
    if "output_dir" in body and str(body.get("output_dir") or "").strip():
        cfg["output_dir"] = str(body["output_dir"]).strip()
    if action == "move" and str(body.get("move_dir") or "").strip():
        cfg["move_dir"] = str(body["move_dir"]).strip()
    cfg["sources"] = [path] if mode == "children" else [os.path.dirname(path) or "/"]
    cfg["min_age_minutes"] = 0          # the user chose this folder on purpose
    cfg["checksum_existing"] = False
    cfg, errors = settings.validate(cfg)
    roots = mounts.browse_roots(CONFIG_DIR)
    for key, label in (("output_dir", "output"), ("move_dir", "move")):    # the source side was checked above
        if cfg[key] and not mounts.inside_roots(cfg[key], roots):
            errors.append(f"The {label} folder {cfg[key]} is not inside a folder mapped into the container")
    if errors:
        return jsonify(ok=False, error="; ".join(errors)), 400
    engine.start(cfg, trigger="one-off", dry_run=bool(body.get("dry_run")),
                 oneoff={"path": path, "mode": mode})
    return jsonify(ok=True)


@app.route("/api/cancel", methods=["POST"])
def api_cancel():
    """Cancel the compression of one folder; the rest of the run carries on."""
    body, bad = json_body()
    if bad:
        return bad
    ok, why = engine.cancel_job(str(body.get("path") or ""))
    return (jsonify(ok=True) if ok else (jsonify(ok=False, error=why), 409))


@app.route("/api/stop", methods=["POST"])
def api_stop():
    return jsonify(ok=engine.stop())


@app.route("/api/history")
def api_history():
    return jsonify(history=list(reversed(engine.history[-100:])))


@app.route("/api/browse")
def api_browse():
    """List sub-folders for the folder picker. Only the folders mapped into the container can be browsed: anything
    else gives the virtual top level, which lists the mapped folders themselves (path "" and top: true)."""
    roots = mounts.browse_roots(CONFIG_DIR)
    top = jsonify(path="", parent=None, top=True, dirs=sorted(roots),
                  error=None if roots else "No folders are mapped into the container yet.")
    raw = request.args.get("path") or ""
    if not raw or not roots:
        return top
    path = os.path.normpath(raw)
    if not os.path.isabs(path) or not mounts.inside_roots(path, roots):
        return top
    is_root = any(os.path.normpath(r) == path for r in roots)
    parent = "" if is_root else os.path.dirname(path)
    try:
        # hidden folders (.name) are listed too; only AutoCompress's own work folders and links that lead out of
        # the mapped folders are left out
        dirs = sorted((e.name for e in os.scandir(path)
                       if e.is_dir() and not e.name.startswith(".autocompress-")
                       and (not e.is_symlink() or mounts.inside_roots(e.path, roots))),
                      key=lambda n: (n.lstrip(".").lower(), n))[:2000]
    except OSError as e:
        return jsonify(path=path, parent=parent, dirs=[], error=str(e))
    return jsonify(path=path, parent=parent, dirs=dirs)


_cfg, _problems, _src = settings.load_with_report()
if _src == "defaults":          # first start: write the settings file now so it always exists in the app data folder
    _saved, _errs = settings.save(_cfg)
    if _saved is None:
        print(f"[settings] could not create the settings file: {'; '.join(_errs)}", flush=True)
    else:
        _src = "file (created at first start)"
print(f"[settings] {settings.SETTINGS_PATH}: {_src}"
      + (f" - ignored invalid values: {'; '.join(_problems)}" if _problems else "")
      + f" | {CONFIG_DIR} is {'a mapped folder (settings persist)' if any(m['config'] for m in mounts.list_mounts(CONFIG_DIR)) else 'NOT a mapped folder - settings will be lost when the container is recreated!'}",
      flush=True)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), threaded=True)
