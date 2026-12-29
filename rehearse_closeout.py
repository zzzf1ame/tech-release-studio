"""Offline rehearsal of close_pypi_account.py's HTTP flow.

A local HTTP server impersonates PyPI: the login page, the password step,
the two-factor page, the account page and the change-password endpoint all
behave the way warehouse behaves, derived from the warehouse source read
during this session:

  * login  -> 303 to /account/two-factor/?<signed token>
  * 2FA    -> form field is ``totp_value`` (TOTPValueMixin), and the POST
              must keep the query string, because warehouse reads the
              two-factor token out of ``request.query_string``
  * change -> ``ChangePasswordForm.__params__`` is
              ["password", "new_password", "password_confirm"], so all three
              must be present in the POST body or the view never matches

The point is to prove the script's request shape before it is pointed at the
real account -- no TOTP, no password, no network.
"""

import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, ".")
import close_pypi_account as cpa

STATE = {"login_hits": 0, "totp_field": None, "totp_query": None,
         "change_params": None, "change_status": 303,
         # the password the fake server currently accepts; a real change
         # would flip this, and the rehearsal needs to be able to model
         # both the success case and the "the change did not stick" case
         "current_password": "old"}

FORM = """<html><body>
<form method="post" action="/account/two-factor/?TOKENVALUE" id="totp-auth-form">
  <input name="csrf_token" type="hidden" value="CSRF123">
  <input name="method" type="hidden" value="auth">
  <input name="totp_value" type="text" value="">
</form>
</body></html>"""

ACCOUNT = """<html><body>
<form method="post" action="#errors">
  <input name="csrf_token" type="hidden" value="CSRF123">
  <input name="password" type="password" value="">
  <input name="new_password" type="password" value="">
  <input name="password_confirm" type="password" value="">
</form>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/account/login/":
            self._send(200, b'<form><input name="csrf_token" value="CSRF123"></form>')
        elif u.path == "/account/two-factor/":
            html = FORM.replace("TOKENVALUE", u.query)
            self._send(200, html.encode())
        elif u.path == "/manage/account/":
            self._send(200, ACCOUNT.encode())
        else:
            self._send(404)

    def do_POST(self):
        u = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode()
        fields = {k: v[0] for k, v in parse_qs(body).items()}

        if u.path == "/account/login/":
            STATE["login_hits"] += 1
            if (fields.get("username") == "zzzf1ame"
                    and fields.get("password") == STATE["current_password"]):
                self._send(303, b"", {"Location": "http://127.0.0.1:%d/account/two-factor/?SIG=abc123" % self.server.server_port})
            else:
                self._send(303, b"", {"Location": "http://127.0.0.1:%d/account/login/" % self.server.server_port})
        elif u.path == "/account/two-factor/":
            STATE["totp_field"] = fields.get("totp_value")
            STATE["totp_query"] = u.query
            if fields.get("totp_value") == "123456":
                self._send(303, b"", {"Location": "http://127.0.0.1:%d/manage/account/" % self.server.server_port})
            else:
                self._send(303, b"", {"Location": "http://127.0.0.1:%d/account/two-factor/?SIG=abc123" % self.server.server_port})
        elif u.path == "/manage/account/":
            STATE["change_params"] = sorted(fields.keys())
            missing = [p for p in ("password", "new_password", "password_confirm")
                       if p not in fields]
            if missing:
                STATE["change_status"] = 200
                self._send(200, b'<p class="form-error">missing: ' + ",".join(missing).encode() + b'</p>')
            else:
                STATE["change_status"] = 303
                if STATE.get("change_takes_effect", True):
                    STATE["current_password"] = fields.get("new_password", "")
                self._send(303, b"", {"Location": "http://127.0.0.1:%d/manage/account/" % self.server.server_port})
        else:
            self._send(404)


def main() -> int:
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_port
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    cpa.BASE = f"http://127.0.0.1:{port}"
    sess = cpa.PyPISession("zzzf1ame", "old")
    sess.totp = "123456"
    status = sess.login()
    print("login status:", status)

    print("2FA field the server received:", STATE["totp_field"])
    print("2FA query string kept:", STATE["totp_query"])

    ok = status == "ok" and STATE["totp_field"] == "123456" and STATE["totp_query"] == "SIG=abc123"
    if not ok:
        print("REHEARSAL FAILED: the two-factor step did not carry the code or the token")
        return 1

    ok = cpa.rotate_password(sess, "BrandNewPassw0rd!")
    print("change-password POST params:", STATE["change_params"])
    print("change-password HTTP status:", STATE["change_status"])

    needed = {"password", "new_password", "password_confirm"}
    if not ok or not needed.issubset(set(STATE["change_params"] or [])):
        print("REHEARSAL FAILED: the change-password request shape is wrong")
        return 1

    # The rotation is only trustworthy if the verdict can actually be told
    # apart afterwards.  probe_password_state has to say REJECTED for the
    # old password and VALID for the new one once the change took effect.
    old_state = cpa.probe_password_state("zzzf1ame", "old")
    new_state = cpa.probe_password_state("zzzf1ame", "BrandNewPassw0rd!")
    print("after a successful change -> old:", old_state, "| new:", new_state)
    if old_state != "REJECTED" or new_state != "VALID":
        print("REHEARSAL FAILED: the post-rotation verdict is not distinguishable")
        return 1

    # And the converse: when the change silently does not stick, the verdict
    # must say so instead of pretending everything is fine -- that is what
    # keeps the on-disk credential from being overwritten for nothing.
    STATE["current_password"] = "old"          # pretend the change was a no-op
    STATE["change_takes_effect"] = False
    ok2 = cpa.rotate_password(sess, "BrandNewPassw0rd!")
    stuck_old = cpa.probe_password_state("zzzf1ame", "old")
    stuck_new = cpa.probe_password_state("zzzf1ame", "BrandNewPassw0rd!")
    print("after a change that did not stick -> old:", stuck_old, "| new:", stuck_new)
    if not ok2 or stuck_old != "VALID" or stuck_new != "REJECTED":
        print("REHEARSAL FAILED: a failed rotation is not detectable")
        return 1

    print("REHEARSAL PASSED: both steps send the fields the server actually expects")
    return 0


if __name__ == "__main__":
    sys.exit(main())
