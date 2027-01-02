"""Login checks. Run:  python3 -I tests/test_auth.py"""
import base64
import importlib
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))
FAILS = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {extra}" if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def load_app(**env):
    for k in ("UI_USERNAME", "UI_PASSWORD"):
        os.environ.pop(k, None)
    os.environ.update(env, NO_SCHEDULER="1", DATA_DIR=tempfile.mkdtemp(prefix="ac-auth-"))
    for m in ("settings", "engine", "main"):
        sys.modules.pop(m, None)
    return importlib.import_module("main")


# --- login enabled
m = load_app(UI_USERNAME="Justin", UI_PASSWORD="p@ss w0rd:with/odd$chars")
c = m.app.test_client()
check("page redirects to /login", c.get("/").status_code == 302 and c.get("/").headers["Location"].endswith("/login"))
r = c.get("/api/status")
check("api returns 401 json", r.status_code == 401 and r.get_json().get("login") is True)
check("health is open", c.get("/health").status_code == 200)
check("login page is open", c.get("/login").status_code == 200)
check("theme.js and styles.css are open (the login page uses them)", c.get("/static/theme.js").status_code == 200 and c.get("/static/styles.css").status_code == 200)
r = c.post("/login", data={"username": "Justin", "password": "wrong"})
check("wrong password rejected", r.status_code == 302 and "e=bad" in r.headers["Location"])
r = c.post("/login", data={"username": "Justin", "password": "p@ss w0rd:with/odd$chars"})
check("right password accepted", r.status_code == 302 and r.headers["Location"].endswith("/") and c.get("/api/status").status_code == 200)
r = c.get("/api/ui/look")
check("look is readable without a login and holds only look fields", r.status_code == 200
      and set(r.get_json()["ui"]) == set(m.UI_DEFAULTS) and "style" in r.get_json()["ui"], r.get_data(as_text=True)[:200])
check("the rest of /api/ui still needs a login", m.app.test_client().get("/api/ui").status_code == 401)
check("settings api works when logged in", c.get("/api/settings").get_json()["auth_enabled"] is True)
c.get("/logout")
check("logout locks it again", c.get("/api/status").status_code == 401)
r = c.post("/login", data={"username": "  jUSTIN ", "password": "p@ss w0rd:with/odd$chars"})
check("username is case-insensitive and trimmed", c.get("/api/status").status_code == 200)
h = {"Authorization": "Basic " + base64.b64encode(b"Justin:p@ss w0rd:with/odd$chars").decode()}
check("basic auth still works for scripts", m.app.test_client().get("/api/status", headers=h).status_code == 200)
c2 = m.app.test_client()
for _ in range(8):
    c2.post("/login", data={"username": "x", "password": "y"})
r = c2.post("/login", data={"username": "Justin", "password": "p@ss w0rd:with/odd$chars"})
check("lockout after repeated failures", "e=locked" in r.headers["Location"] and c2.get("/api/status").status_code == 401)


# --- basic auth shares the lockout counter and is logged
import io
from contextlib import redirect_stdout


def basic(user, pw):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}


m = load_app(UI_USERNAME="Justin", UI_PASSWORD="secret")
c3 = m.app.test_client()
buf = io.StringIO()
with redirect_stdout(buf):
    for _ in range(8):
        r = c3.get("/api/status", headers=basic("evil\nuser\x1b[31m", "nope"))
log = buf.getvalue()
check("basic auth failure answers 401", r.status_code == 401)
check("basic auth failures are logged", log.count("[auth] failed basic auth") == 8, log)
check("control characters never reach the log line", "\x1b" not in log and log.count("\n") == 8, repr(log))
r = c3.get("/api/status", headers=basic("Justin", "secret"))
check("basic auth is refused while locked, even with the right password", r.status_code == 429, r.status_code)
r = c3.post("/login", data={"username": "Justin", "password": "secret"})
check("the form login is locked by the same counter", "e=locked" in r.headers["Location"])
check("a request without credentials is not counted", len(m._fails.get("127.0.0.1", [])) == 8)
m._fails["127.0.0.1"] = [time.time() - 400] * 8       # the window has passed
r = c3.get("/api/status", headers=basic("Justin", "secret"))
check("lock ends after the window and old entries are pruned", r.status_code == 200 and "127.0.0.1" not in m._fails, m._fails)
m._fails.update({"10.0.0.1": [time.time() - 500], "10.0.0.2": []})
m._locked("10.0.0.3")
check("stale addresses are forgotten", not m._fails, m._fails)
m = load_app(UI_USERNAME="Justin", UI_PASSWORD="secret")
c4 = m.app.test_client()
c4.get("/api/status", headers=basic("Justin", "bad"))
c4.post("/login", data={"username": "Justin", "password": "bad"})
check("form and basic failures add up", len(m._fails["127.0.0.1"]) == 2)

# --- behind Tailscale Serve/Funnel every visitor arrives from 127.0.0.1 with X-Forwarded-For
m._fails.clear()
def via_serve(client_addr):
    return m.app.test_client(), {"REMOTE_ADDR": "127.0.0.1"}, {"X-Forwarded-For": client_addr}
cs, env, hdr = via_serve("100.64.0.7")
for _ in range(8):
    cs.post("/login", data={"username": "x", "password": "y"}, environ_base=env, headers=hdr)
check("serve: the failing tailnet device is locked out", "e=locked" in cs.post("/login", data={"username": "x", "password": "y"}, environ_base=env, headers=hdr).headers["Location"])
check("serve: the lockout is keyed by the forwarded address", "100.64.0.7" in m._fails and "127.0.0.1" not in m._fails, list(m._fails))
co, env2, hdr2 = via_serve("100.64.0.8")
r = co.post("/login", data={"username": "Justin", "password": "secret"}, environ_base=env2, headers=hdr2)
check("serve: another device can still log in", "e=locked" not in r.headers["Location"] and co.get("/api/status", environ_base=env2, headers=hdr2).status_code == 200)
check("serve: only the last X-Forwarded-For entry counts (a client can't pick its own key)",
      m.app.test_request_context("/", environ_base={"REMOTE_ADDR": "::1"}, headers={"X-Forwarded-For": "1.2.3.4, 100.64.0.9"}).__enter__() is not None and m.client_ip() == "100.64.0.9")
with m.app.test_request_context("/", environ_base={"REMOTE_ADDR": "192.168.1.50"}, headers={"X-Forwarded-For": "100.64.0.9"}):
    check("a LAN client can't fake its address with X-Forwarded-For", m.client_ip() == "192.168.1.50")
with m.app.test_request_context("/", environ_base={"REMOTE_ADDR": "127.0.0.1"}):
    check("loopback without the header stays 127.0.0.1", m.client_ip() == "127.0.0.1")
r = cs.get("/login", environ_base=env, headers={**hdr, "X-Forwarded-Proto": "https", "Host": "autoapp.tail1234.ts.net"})
check("serve: pages answer under the tailnet name", r.status_code == 200)
r = m.app.test_client().get("/", environ_base=env, headers={**hdr, "Host": "autoapp.tail1234.ts.net"})
check("serve: redirects stay relative (no LAN address in Location)", r.status_code == 302 and r.headers["Location"].startswith("/login"), r.headers.get("Location"))
m._fails.clear()

# --- blank username falls back to admin
m = load_app(UI_USERNAME="", UI_PASSWORD="secret")
c = m.app.test_client()
c.post("/login", data={"username": "admin", "password": "secret"})
check("blank UI_USERNAME falls back to admin", c.get("/api/status").status_code == 200)

# --- a body that is not a JSON object is a 400, never a 500
m = load_app()
c = m.app.test_client()
for url in ("/api/settings", "/api/run", "/api/run-folder", "/api/cancel", "/api/ui"):
    bad = []
    for body in ("[1, 2]", "5", '"text"', "null", "true"):
        r = c.post(url, data=body, content_type="application/json")
        if r.status_code != 400 or not (r.get_json() or {}).get("error"):
            bad.append((body, r.status_code))
    check(f"{url}: non-object JSON gives 400 with an error", not bad, bad)
r = c.post("/api/cancel", json={"path": "/nothing"})
check("an object body still works", r.status_code == 409)
r = c.post("/api/ui", data="", content_type="application/json")
check("an empty body is still treated as {}", r.status_code == 200)
r = c.post("/api/ui", data="  \n ", content_type="application/json")
check("a whitespace-only body is treated as {}", r.status_code == 200)

# --- no password = open
m = load_app()
c = m.app.test_client()
check("no password: UI open", c.get("/api/status").status_code == 200 and c.get("/login").status_code == 302)


# --- a changed password or user name signs everyone out (the session carries a keyed hash of both)
m = load_app(UI_USERNAME="", UI_PASSWORD="secret")
c = m.app.test_client()
c.post("/login", data={"username": "admin", "password": "secret"})
keep = open(os.path.join(os.environ["DATA_DIR"], "secret.key")).read()
NAME = m.app.config["SESSION_COOKIE_NAME"]
cookie = c.get_cookie(NAME).value
for env, ok in (({"UI_PASSWORD": "secret"}, True), ({"UI_PASSWORD": "secret", "UI_USERNAME": "ADMIN"}, True),
                ({"UI_PASSWORD": "new"}, False), ({"UI_PASSWORD": "secret", "UI_USERNAME": "other"}, False)):
    m = load_app(**env)
    m.app.secret_key = keep                                       # the same app data folder
    c = m.app.test_client()
    c.set_cookie(NAME, cookie)
    check(f"old sign-in after a restart with {sorted(env.items())}: {'kept' if ok else 'ended'}",
          (c.get("/api/status").status_code == 200) is ok)
    check(f"  ... and the login page agrees ({'kept' if ok else 'ended'})",
          (c.get("/login").status_code == 302) is ok)
m = load_app(UI_PASSWORD="x")
m.app.secret_key = keep
with m.app.test_client() as c:
    with c.session_transaction() as old:
        old["ok"] = True                                          # a cookie from before this check existed
    check("sign-ins from older builds are not accepted", c.get("/api/status").status_code == 401)
    r = c.get("/login")
    check("protective headers", r.headers.get("X-Content-Type-Options") == "nosniff"
          and r.headers.get("X-Frame-Options") == "SAMEORIGIN" and r.headers.get("Referrer-Policy") == "same-origin", dict(r.headers))
    check("the login page's files are open", all(c.get(f).status_code == 200 for f in ("/static/theme.js", "/static/styles.css")))

print("\nALL PASSED" if not FAILS else f"\nFAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
