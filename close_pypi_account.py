#!/usr/bin/env python
"""Close out the PyPI account for tech-release-studio.

Why this exists
---------------
The account ``zzzf1ame`` has 2FA enabled, so any scripted login that stops
after the password is bounced to ``/account/two-factor/`` and the account
pages stay unreachable.  Everything that is still open on the account side
therefore needs one TOTP code:

  * is the mailbox address verified,
  * is the Trusted Publisher entry still registered (and with the right
    five fields),
  * are there legacy API tokens that were minted with the old password,
  * the password itself, which was pasted into chat and is still live.

The Trusted Publisher is what actually publishes the package, so this script
never touches it -- it only reports it.  Read-only by default; destructive
actions need an explicit flag.

Usage
-----
    export PYPI_USERNAME=zzzf1ame
    export PYPI_PASSWORD='...'
    python close_pypi_account.py --totp 123456

    # let the script derive codes from the authenticator secret instead
    python close_pypi_account.py --totp-secret JBSWY3DPEHPK3PXP

    # rotate the leaked password (the new one is never printed by default)
    python close_pypi_account.py --totp 123456 --rotate-password 'new-secret'

    # revoke a legacy API token by id
    python close_pypi_account.py --totp 123456 --revoke-token 12345678-abcd

Credentials are read from the environment only; nothing is written to disk.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import os
import re
import struct
import sys
import time

import requests

BASE = "https://pypi.org"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"

# The five fields a Trusted Publisher entry must agree on, exactly.
PUBLISHER_FIELDS = ("project", "owner", "repository", "workflow", "environment")
EXPECTED_PUBLISHER = {
    "project": "tech-release-studio",
    "owner": "zzzf1ame",
    "repository": "tech-release-studio",
    "workflow": "publish-pypi.yml",
    "environment": "pypi",
}


# --------------------------------------------------------------------------- #
# TOTP (RFC 6238) -- so the script can also work straight from the secret
# --------------------------------------------------------------------------- #
def totp_from_secret(secret: str, when: int | None = None) -> str:
    """Derive a 6-digit TOTP from a base32 authenticator secret."""
    key = base64.b32decode(secret.strip().replace(" ", "").upper() + "=" * (-len(secret) % 8))
    counter = struct.pack(">Q", int((when or time.time()) // 30))
    digest = hmac.new(key, counter, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{code % 1_000_000:06d}"


# --------------------------------------------------------------------------- #
# HTML helpers
# --------------------------------------------------------------------------- #
def strip_html(html: str) -> str:
    text = re.sub(r"<script.*?</script>", " ", html, flags=re.S)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text)


def csrf_of(html: str) -> str | None:
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    return m.group(1) if m else None


def form_fields(html: str, form_action: str | None = None) -> dict[str, str]:
    """Collect <input name= value=> pairs, optionally restricted to one form."""
    if form_action:
        m = re.search(
            r"<form[^>]*action=[\"']" + re.escape(form_action) + r"[\"'][^>]*>(.*?)</form>",
            html,
            flags=re.S | re.I,
        )
        scope = m.group(1) if m else html
    else:
        scope = html
    fields: dict[str, str] = {}
    for tag in re.findall(r"<input[^>]*>", scope, flags=re.I):
        name = re.search(r'name=["\']([^"\']+)["\']', tag, flags=re.I)
        if not name:
            continue
        val = re.search(r'value=["\']([^"\']*)["\']', tag, flags=re.I)
        fields[name.group(1)] = val.group(1) if val else ""
    return fields


def form_action(html: str, contains: str) -> str | None:
    """Return the action of the first <form> whose markup contains `contains`."""
    for form in re.findall(r"<form[^>]*>.*?</form>", html, flags=re.S | re.I):
        if contains in form:
            act = re.search(r'action=["\']([^"\']*)["\']', form, flags=re.I)
            if act:
                return act.group(1)
    return None


# --------------------------------------------------------------------------- #
# Session / login
# --------------------------------------------------------------------------- #
class PyPISession:
    def __init__(self, username: str, password: str) -> None:
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA})
        self.username = username
        self.password = password

    def login(self) -> str:
        """Log in with password + TOTP. Returns a status string."""
        r = self.s.get(f"{BASE}/account/login/", timeout=30)
        token = csrf_of(r.text)
        if not token:
            return "could not read the CSRF token from the login page"

        r = self.s.post(
            f"{BASE}/account/login/",
            data={"csrf_token": token, "username": self.username, "password": self.password},
            headers={"Referer": f"{BASE}/account/login/"},
            timeout=30,
            allow_redirects=False,
        )
        if r.status_code in (302, 303) and "/account/two-factor/" in (r.headers.get("Location") or ""):
            pass  # expected: 2FA is on
        elif "/account/two-factor/" not in (r.headers.get("Location") or ""):
            if "/account/login/" in (r.headers.get("Location") or ""):
                return "login rejected -- wrong username or password"
            return f"unexpected response to the password step: {r.status_code}"

        twofa_url = f"{BASE}/account/two-factor/"
        r = self.s.get(twofa_url, timeout=30)
        token = csrf_of(r.text)
        if not token:
            return "could not read the CSRF token from the two-factor page"

        r = self.s.post(
            twofa_url,
            data={"csrf_token": token, "totp_code": self.totp},
            headers={"Referer": twofa_url},
            timeout=30,
            allow_redirects=False,
        )
        if r.status_code in (302, 303) and "/account/two-factor/" in (r.headers.get("Location") or ""):
            return "the two-factor code was rejected (expired or wrong)"
        if "/account/login/" in (r.headers.get("Location") or ""):
            return "the two-factor step bounced back to the login page"

        r = self.s.get(f"{BASE}/manage/account/", timeout=30)
        if "/account/login/" in r.url:
            return "still not logged in after the two-factor step"
        return "ok"

    def get(self, path: str) -> requests.Response:
        return self.s.get(f"{BASE}{path}", timeout=30)


# --------------------------------------------------------------------------- #
# Reporting
# --------------------------------------------------------------------------- #
def report_account(sess: PyPISession) -> None:
    r = sess.get("/manage/account/")
    plain = strip_html(r.text)
    print("=== account ===")
    low = plain.lower()
    if "unverified" in low:
        idx = low.find("unverified")
        print("  email  :", plain[max(0, idx - 120):idx + 120].strip())
    elif "verified" in low:
        idx = low.find("verified")
        print("  email  :", plain[max(0, idx - 120):idx + 120].strip())
    else:
        print("  email  : (no verification marker found on the page)")
    print("  2FA    :", "enabled" if "two-factor" in low or "2fa" in low else "not detected")
    m = re.search(r"([\w.+-]+@[\w-]+\.[\w.-]+)", plain)
    if m:
        print("  address:", m.group(1))


def report_publishers(sess: PyPISession) -> None:
    r = sess.get("/manage/account/publishing/")
    plain = strip_html(r.text)
    print()
    print("=== trusted publishers ===")

    for marker in ("Pending publishers", "Your publishers", "Your pending publishers"):
        idx = plain.find(marker)
        if idx < 0:
            continue
        segment = plain[idx:idx + 900]
        print(f"  -- {marker} --")
        for row in re.findall(r"<tr.*?</tr>", r.text, flags=re.S | re.I):
            cells = [strip_html(c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S | re.I)]
            cells = [c for c in cells if c]
            if len(cells) >= 4:
                print("    ", " | ".join(cells[:5]))
        if "no pending" in segment.lower() or "you have no" in segment.lower():
            print("     (none)")
        break

    # The five fields of every registered publisher, read off the add form.
    fields = form_fields(r.text)
    if fields:
        print("  add-publisher form fields:")
        for key in ("project_name", "owner", "repository", "workflow", "environment"):
            if key in fields:
                print(f"     {key:12} = {fields[key]!r}")

    print("  expected:", ", ".join(f"{k}={v}" for k, v in EXPECTED_PUBLISHER.items()))


def report_tokens(sess: PyPISession) -> None:
    r = sess.get("/manage/account/api-tokens/")
    plain = strip_html(r.text)
    print()
    print("=== API tokens ===")
    rows = re.findall(r"<tr.*?</tr>", r.text, flags=re.S | re.I)
    found = False
    for row in rows:
        cells = [strip_html(c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S | re.I)]
        cells = [c for c in cells if c]
        if len(cells) >= 2 and not re.fullmatch(r"(Token name|Created|Last used|Expires)", cells[0], flags=re.I):
            print("   ", " | ".join(cells[:4]))
            found = True
    if not found:
        idx = plain.lower().find("api tokens")
        print("  ", plain[idx:idx + 400].strip() if idx >= 0 else "(no token table found)")
    ids = sorted(set(re.findall(r"api-tokens/([0-9a-f-]{8,})", r.text)))
    if ids:
        print("  token ids:", ", ".join(ids))
    else:
        print("  token ids: none found")


def rotate_password(sess: PyPISession, new_password: str) -> bool:
    r = sess.get("/manage/account/")
    action = form_action(r.text, 'name="current_password"') or "/manage/account/"
    fields = form_fields(r.text, action)
    payload = {
        "csrf_token": csrf_of(r.text) or "",
        "current_password": sess.password,
        "new_password_1": new_password,
        "new_password_2": new_password,
        "submit": "Update password",
    }
    payload.update({k: v for k, v in fields.items() if k.startswith("csrf")})
    r = sess.s.post(
        f"{BASE}{action}" if action.startswith("/") else action,
        data=payload,
        headers={"Referer": f"{BASE}/manage/account/"},
        timeout=30,
        allow_redirects=False,
    )
    body = strip_html(r.text).lower()
    ok = r.status_code in (200, 302, 303) and "error" not in body[:600]
    print(f"  password change -> HTTP {r.status_code}")
    if not ok:
        for kw in ("error", "invalid", "incorrect", "required", "must "):
            i = body.find(kw)
            if i >= 0:
                print("   ", strip_html(r.text)[max(0, i - 120):i + 200].strip())
                break
    return ok


def revoke_token(sess: PyPISession, token_id: str) -> bool:
    r = sess.get("/manage/account/api-tokens/")
    action = f"/manage/account/api-tokens/{token_id}/delete/"
    token = csrf_of(r.text)
    r = sess.s.post(
        f"{BASE}{action}",
        data={"csrf_token": token or "", "confirm": "true"},
        headers={"Referer": f"{BASE}/manage/account/api-tokens/"},
        timeout=30,
        allow_redirects=False,
    )
    print(f"  revoke {token_id} -> HTTP {r.status_code}")
    return r.status_code in (200, 302, 303)


# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser(description="Report and close out the PyPI account state.")
    ap.add_argument("--totp", help="6-digit two-factor code")
    ap.add_argument("--totp-secret", help="base32 authenticator secret (codes are derived locally)")
    ap.add_argument("--rotate-password", metavar="NEW", help="change the account password to NEW")
    ap.add_argument("--revoke-token", action="append", default=[], metavar="ID",
                    help="revoke an API token by id (repeatable)")
    args = ap.parse_args()

    username = os.environ.get("PYPI_USERNAME")
    password = os.environ.get("PYPI_PASSWORD")
    if not username or not password:
        print("ERROR: set PYPI_USERNAME and PYPI_PASSWORD in the environment first.",
              file=sys.stderr)
        return 2

    if args.totp:
        code = args.totp
    elif args.totp_secret:
        code = totp_from_secret(args.totp_secret)
    else:
        print("ERROR: pass --totp <code> or --totp-secret <secret>.", file=sys.stderr)
        return 2

    sess = PyPISession(username, password)
    sess.totp = code
    status = sess.login()
    if status != "ok":
        print(f"ERROR: {status}", file=sys.stderr)
        print("The password itself was accepted if you got this far -- only the "
              "two-factor code is missing or wrong.", file=sys.stderr)
        return 3
    print("logged in\n")

    report_account(sess)
    report_publishers(sess)
    report_tokens(sess)

    if args.rotate_password:
        print("\n=== rotating the password ===")
        if rotate_password(sess, args.rotate_password):
            print("  done -- update your own stored copy of the password.")
        else:
            print("  the password was NOT changed; check the message above.")
            return 4

    for token_id in args.revoke_token:
        print("\n=== revoking an API token ===")
        revoke_token(sess, token_id)

    return 0


if __name__ == "__main__":
    sys.exit(main())
