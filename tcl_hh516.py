#!/usr/bin/env python3
"""
Client minimale per il router TCL LinkHub HH516 (login di tipo 7).

Riproduce quello che fa la pagina web del router: richieste JSON-RPC su
/jrd/webapi?name=<Comando>, con parametri cifrati (AES-256-CBC) e firmati (HMAC-SHA256).
Le costanti qui sotto sono quelle scritte nel JavaScript che il router stesso serve.

Uso (la password si passa SOLO da variabile d'ambiente):
    export ROUTER_PASSWORD='...'
    python tcl_hh516.py status
    python tcl_hh516.py call GetWlanSettings
    python tcl_hh516.py call GetConnectedDeviceList
    python tcl_hh516.py --show-secrets call GetWlanSettings

Dipendenze: pip install requests cryptography
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import random
import sys
import time

import requests
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

HEADER_KEY = "KSDHSDFOGQ5WERYTUIQWERTYUISDFG1HJZXCVCXBN2GDSMNDHKVKFsVBNf"
FREE_KEY = "ebf9888aad9f7b1a6743bf9096b12bb0"
HMAC_KEY = "fa721bc36675e4c212db48135e8666e1"
USER_XOR_KEY = "e5dl12XYVggihggafXWf0f2YSf2Xngd1"
FREE_APIS = {'SetQuickSetupprivacyPolicy', 'GetVersionInfo', 'SetPrivacySettings', 'GetSimStatus', 'Login', 'GetLogoutTimeSettings', 'GetPrivacySettings', 'GetCurrentLanguage', 'SetLanguage', 'GetApStatus', 'GetDeviceSt', 'GetApSystemInfo', 'GetModemStatus', 'GetLoginState', 'GetQuickSetupprivacyPolicy', 'GetSystemConfig', 'GetQuickSetup'}

SENSITIVE_HINTS = ("pass", "psw", "pwd", "key", "token", "secret", "pin", "puk")


class RouterError(Exception):
    def __init__(self, code, message=""):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _key_iv(passphrase, salt):
    d = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, 50, 48)
    return d[:32], d[32:]


def encrypt(text, passphrase):
    salt = os.urandom(8)
    key, iv = _key_iv(passphrase, salt)
    padder = padding.PKCS7(128).padder()
    data = padder.update(text.encode("utf-8")) + padder.finalize()
    enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    return base64.b64encode(b"Salted__" + salt + enc.update(data) + enc.finalize()).decode()


def decrypt(b64, passphrase):
    raw = base64.b64decode(b64)
    if raw[:8] != b"Salted__":
        raise ValueError("risposta cifrata in formato inatteso")
    key, iv = _key_iv(passphrase, raw[8:16])
    dec = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    pt = dec.update(raw[16:]) + dec.finalize()
    return pt[: -pt[-1]].decode("utf-8")


def sign(text):
    return hmac.new(HMAC_KEY.encode(), text.encode("utf-8"), hashlib.sha256).hexdigest()


def obfuscate_user(user):
    out = []
    for i, ch in enumerate(user):
        k = ord(USER_XOR_KEY[i % len(USER_XOR_KEY)])
        c = ord(ch)
        out.append((240 & k) | ((15 & c) ^ (15 & k)))
        out.append((240 & k) | ((c >> 4) ^ (15 & k)))
    return "".join(chr(x) for x in out)


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha512", password.encode("utf-8"), salt.encode("utf-8"), 1024, 64
    ).hex()


class TclRouter:
    def __init__(self, host="192.168.1.1", user="admin", password="", timeout=15):
        self.base = f"http://{host}/jrd/webapi"
        self.host = host
        self.user = user
        self.password = password
        self.timeout = timeout
        self.token = None
        self.session_key = None
        self.http = requests.Session()

    def call(self, name, params=None):
        if name in FREE_APIS:
            key = FREE_KEY
        elif self.session_key:
            key = self.session_key
        else:
            raise RouterError("NOT_LOGGED_IN", f"{name} richiede il login")
        p = dict(params or {})
        p["_"] = int(time.time() * 1000)
        text = json.dumps(p, separators=(",", ":"), ensure_ascii=False)
        body = {
            "_": int(time.time() * 1000),
            "id": f"{random.random() * 100:.1f}",
            "jsonrpc": "2.0",
            "method": name,
            "params": encrypt(text, key),
            "hmac": sign(text),
        }
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            "Origin": f"http://{self.host}",
            "Referer": f"http://{self.host}/",
            "_TclRequestVerificationKey": HEADER_KEY,
            "custom_id": "IE",
            "device_name": "HH516",
        }
        if self.token:
            headers["_TclRequestVerificationToken"] = self.token
        r = self.http.post(
            f"{self.base}?name={name}", data=json.dumps(body), headers=headers,
            timeout=self.timeout,
        )
        r.raise_for_status()
        j = r.json()
        if "error" in j:
            e = j["error"]
            raise RouterError(e.get("code"), e.get("message", ""))
        res = j.get("result")
        if isinstance(res, str):
            res = json.loads(decrypt(res, key))
        return res

    def login(self):
        st = self.call("GetDeviceSt")
        salt = st["Salt"]
        h = hash_password(self.password, salt)
        res = self.call("Login", {"UserName": obfuscate_user(self.user), "Password": h})
        self.token = res["token"]
        self.session_key = h[64:] + h[:64]
        return res

    def logout(self):
        try:
            self.call("Logout")
        finally:
            self.token = None
            self.session_key = None


def mask(obj, show=False):
    if show:
        return obj
    if isinstance(obj, dict):
        return {
            k: ("***" if any(h in k.lower() for h in SENSITIVE_HINTS) and v not in ("", None)
                else mask(v)) for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [mask(x) for x in obj]
    return obj


def main():
    ap = argparse.ArgumentParser(description="Client TCL LinkHub HH516")
    ap.add_argument("--host", default=os.environ.get("ROUTER_HOST", "192.168.1.1"))
    ap.add_argument("--user", default=os.environ.get("ROUTER_USER", "admin"))
    ap.add_argument("--show-secrets", action="store_true", help="non nascondere password e chiavi")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="login e lettura di modem, SIM e Wi-Fi")
    c = sub.add_parser("call", help="chiama un comando qualsiasi")
    c.add_argument("name")
    c.add_argument("--params", default="{}", help="JSON dei parametri")
    a = ap.parse_args()

    pw = os.environ.get("ROUTER_PASSWORD")
    if not pw:
        sys.exit("Imposta la variabile d'ambiente ROUTER_PASSWORD")
    r = TclRouter(a.host, a.user, pw)
    try:
        r.login()
        print("Login riuscito.")
        calls = ["GetModemStatus", "GetSimStatus", "GetApStatus"] if a.cmd == "status" else [a.name]
        for n in calls:
            params = json.loads(a.params) if a.cmd == "call" else None
            print(f"\n== {n}")
            print(json.dumps(mask(r.call(n, params), a.show_secrets), indent=2, ensure_ascii=False))
    except RouterError as e:
        sys.exit(f"Errore del router: {e}")
    finally:
        try:
            r.logout()
        except Exception:
            pass


if __name__ == "__main__":
    main()
