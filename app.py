import hmac, os, secrets, threading, time
from functools import wraps
import requests
from flask import Flask, jsonify, request, send_from_directory, session
from tcl_hh516 import TclRouter, RouterError, mask

DATA = os.environ.get("DATA_DIR", "/data")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
if not APP_PASSWORD or not os.environ.get("ROUTER_PASSWORD"):
    raise SystemExit("Imposta APP_PASSWORD e ROUTER_PASSWORD")

os.makedirs(DATA, exist_ok=True)
kf = os.path.join(DATA, "secret.key")
if not os.path.exists(kf):
    open(kf, "w").write(secrets.token_hex(32))
app = Flask(__name__, static_folder="static")
app.secret_key = open(kf).read().strip()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
                  PERMANENT_SESSION_LIFETIME=7 * 86400)

RELOGIN = {"-32698", "-32699", "-32608", "-32607"}
IDLE = 45  # secondi: poi il pannello esce dal router, cosi' la sua pagina web resta libera


class Gateway:
    def __init__(self):
        self.r = TclRouter(os.environ.get("ROUTER_HOST", "192.168.1.1"),
                           os.environ.get("ROUTER_USER", "admin"), os.environ["ROUTER_PASSWORD"])
        self.lock = threading.RLock()
        self.timer = None

    def call(self, name, params=None):
        with self.lock:
            for attempt in (0, 1):
                try:
                    if not self.r.token:
                        self.r.login()
                    res = self.r.call(name, params)
                    self._arm()
                    return res
                except RouterError as e:
                    self.r.token = self.r.session_key = None
                    if attempt == 1 or str(e.code) not in RELOGIN:
                        raise

    def _arm(self):
        if self.timer:
            self.timer.cancel()
        self.timer = threading.Timer(IDLE, self._idle)
        self.timer.daemon = True
        self.timer.start()

    def _idle(self):
        with self.lock:
            try:
                self.r.logout()
            except Exception:
                self.r.token = self.r.session_key = None


gw = Gateway()
fails = {"n": 0, "until": 0}


def auth(f):
    @wraps(f)
    def w(*a, **k):
        if not session.get("ok"):
            return jsonify(error="auth"), 401
        if request.method == "POST" and request.headers.get("X-App") != "1":
            return jsonify(error="richiesta non valida"), 400
        return f(*a, **k)
    return w


@app.errorhandler(RouterError)
def _re(e):
    return jsonify(error=f"Errore del router: {e}"), 502


@app.errorhandler(requests.RequestException)
def _rq(e):
    return jsonify(error="Router non raggiungibile"), 504


@app.get("/")
def index():
    return send_from_directory("static", "index.html")


@app.post("/api/login")
def login():
    if time.time() < fails["until"]:
        return jsonify(error="Troppi tentativi, riprova tra un minuto"), 429
    pw = (request.get_json(silent=True) or {}).get("password", "")
    if hmac.compare_digest(pw.encode(), APP_PASSWORD.encode()):
        fails["n"] = 0
        session.permanent = True
        session["ok"] = True
        return jsonify(ok=True)
    fails["n"] += 1
    if fails["n"] >= 5:
        fails.update(n=0, until=time.time() + 60)
    time.sleep(1)
    return jsonify(error="Password errata"), 401


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@app.get("/api/me")
def me():
    return jsonify(ok=bool(session.get("ok")))


def optional(name):
    """Comando facoltativo: se il router non lo conosce, il pannello funziona lo stesso."""
    try:
        return mask(gw.call(name))
    except RouterError:
        return {}


@app.get("/api/status")
@auth
def status():
    return jsonify(modem=gw.call("GetModemStatus"), sim=mask(gw.call("GetSimStatus")),
                   ap=gw.call("GetApStatus"), net=mask(gw.call("GetNetworkInfo")),
                   conn=optional("GetConnectionState"), usage=optional("GetUsageSettings"))


@app.get("/api/devices")
@auth
def devices():
    d = gw.call("GetConnectedDeviceList").get("ConnectedList", [])
    b = gw.call("GetBlockDeviceList").get("BlockList", [])
    return jsonify(connected=d, blocked=b)


@app.post("/api/devices/<action>")
@auth
def device_action(action):
    if action not in ("block", "unblock"):
        return jsonify(error="azione sconosciuta"), 404
    d = request.get_json() or {}
    p = {"DeviceName": d.get("name", ""), "MacAddress": d.get("mac", "")}
    if not p["MacAddress"]:
        return jsonify(error="MAC mancante"), 400
    gw.call("SetConnectedDeviceBlock" if action == "block" else "SetDeviceUnblock", p)
    return jsonify(ok=True)


SECTIONS = ("AP2G", "AP5G", "AP2G_guest", "AP5G_guest")


@app.get("/api/wifi")
@auth
def wifi():
    return jsonify(mask(gw.call("GetWlanSettings")))


@app.post("/api/wifi")
@auth
def wifi_set():
    d = request.get_json() or {}
    sec = d.get("section")
    if sec not in SECTIONS:
        return jsonify(error="sezione non valida"), 400
    wl = gw.call("GetWlanSettings")
    ap = wl[sec]
    if d.get("ssid") not in (None, ""):
        if not 1 <= len(d["ssid"].encode()) <= 32:
            return jsonify(error="Il nome Wi-Fi deve essere di 1-32 caratteri"), 400
        ap["Ssid"] = d["ssid"]
    if d.get("key"):
        if not 8 <= len(d["key"]) <= 63:
            return jsonify(error="La password Wi-Fi deve avere 8-63 caratteri"), 400
        ap["WpaKey"] = d["key"]
    if d.get("channel") not in (None, ""):
        ap["Channel"] = int(d["channel"])
    if "enabled" in d:
        v = 1 if d["enabled"] else 0
        ap["ApStatus"] = v
        if sec.endswith("_guest"):  # la pagina del router tiene allineate le due reti ospiti
            wl["AP2G_guest"]["ApStatus"] = wl["AP5G_guest"]["ApStatus"] = v
    gw.call("SetWlanSettings", wl)
    return jsonify(ok=True)


@app.post("/api/reboot")
@auth
def reboot():
    gw.call("SetDeviceReboot", {})
    gw.r.token = gw.r.session_key = None
    return jsonify(ok=True)


@app.get("/api/raw/<name>")
@auth
def raw(name):
    if not name.startswith(("Get", "get")) or not name.isalnum():
        return jsonify(error="solo comandi di lettura (Get...)"), 400
    return jsonify(mask(gw.call(name)))
