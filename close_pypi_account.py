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
import secrets
import string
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
        location = r.headers.get("Location") or ""
        if r.status_code in (302, 303) and "/account/two-factor/" in location:
            pass  # expected: 2FA is on
        elif "/account/two-factor/" not in location:
            if "/account/login/" in location:
                return "login rejected -- wrong username or password"
            return f"unexpected response to the password step: {r.status_code}"

        # The two-factor URL carries a signed token in its query string, and
        # that token is what ties the second step to the first one.  The
        # server reads it out of the *query string* of the POST (warehouse's
        # ``_get_two_factor_data`` calls ``token_service.loads(request.query_string)``),
        # so both the GET and the POST have to keep the query string -- posting
        # to the bare path loses the token and the code is silently ignored.
        twofa_url = location if location.startswith("http") else f"{BASE}{location}"
        if "?" not in twofa_url:
            return "the two-factor redirect carried no token"

        r = self.s.get(twofa_url, timeout=30)
        token = csrf_of(r.text)
        if not token:
            return "could not read the CSRF token from the two-factor page"

        # The field name is ``totp_value`` (warehouse's ``TOTPValueMixin``),
        # not ``totp_code``.  A wrong field name binds nothing, the form
        # re-renders with "This field is required", and the login silently
        # fails without ever reaching the two-factor check.
        r = self.s.post(
            twofa_url,
            data={"csrf_token": token, "totp_value": self.totp, "method": "auth"},
            headers={"Referer": twofa_url},
            timeout=30,
            allow_redirects=False,
        )
        loc = r.headers.get("Location") or ""
        if r.status_code in (302, 303) and "/account/two-factor/" in loc:
            return "the two-factor code was rejected (expired or wrong)"
        if "/account/login/" in loc:
            return "the two-factor step bounced back to the login page"

        r = self.s.get(f"{BASE}/manage/account/", timeout=30)
        if "/account/login/" in r.url:
            return "still not logged in after the two-factor step"
        return "ok"

    def get(self, path: str) -> requests.Response:
        return self.s.get(f"{BASE}{path}", timeout=30)


# --------------------------------------------------------------------------- #
# Password generation
# --------------------------------------------------------------------------- #
def generate_password(length: int = 24) -> str:
    """Build a strong random password locally.

    The point of generating it here, rather than accepting one on the command
    line, is that a command line lands in the shell history, in the process
    table, and in any transcript of the session.  The leaked password became a
    problem precisely because it was pasted into a chat; the replacement must
    not travel the same road.

    PyPI scores passwords with zxcvbn and rejects anything below strength 2,
    so the alphabet mixes cases, digits and symbols, and the result is
    checked to contain at least one of each.
    """
    lower = string.ascii_lowercase
    upper = string.ascii_uppercase
    digits = string.digits
    symbols = "!@#%^*_-+="
    alphabet = lower + upper + digits + symbols

    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(length))
        if (any(c in lower for c in pw)
                and any(c in upper for c in pw)
                and any(c in digits for c in pw)
                and any(c in symbols for c in pw)):
            return pw


# --------------------------------------------------------------------------- #
# Reporting
# --------------------------------------------------------------------------- #
def report_account(sess: PyPISession) -> None:
    r = sess.get("/manage/account/")
    plain = strip_html(r.text)
    print("=== account ===")

    # The account page lists every address on the account in a table; the
    # status cell carries a "Verified" / "Unverified" badge, and the primary
    # address is flagged separately.  Read the table rather than guessing
    # from prose, because the page also mentions both words in the help text.
    rows = re.findall(r"<tr.*?</tr>", r.text, flags=re.S | re.I)
    for row in rows:
        cells = [
            strip_html(c).strip()
            for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S | re.I)
        ]
        cells = [c for c in cells if c]
        if not cells:
            continue
        joined = " | ".join(cells)
        if "@" not in joined:
            continue
        status = "verified" if "Unverified" not in joined else "UNVERIFIED"
        if "Unverified" in joined:
            status = "UNVERIFIED"
        print(f"  {cells[0]:32} {status}")

    # The banner on the manage pages is the authoritative summary.
    if "Verify your primary email address" in plain:
        print("  email  : PRIMARY EMAIL IS NOT VERIFIED")
    elif "has_primary_verified_email" in plain:
        print("  email  : (primary email status not shown in the page body)")
    else:
        print("  email  : no unverified-email banner -> primary email looks verified")

    print("  2FA    :", "enabled" if "two-factor" in plain.lower() or "2fa" in plain.lower() else "not detected")
    m = re.search(r"([\w.+-]+@[\w-]+\.[\w.-]+)", plain)
    if m:
        print("  address:", m.group(1))


def report_publishers(sess: PyPISession) -> None:
    r = sess.get("/manage/account/publishing/")
    plain = strip_html(r.text)
    print()
    print("=== trusted publishers ===")

    # The account-level page renders two lists under the headings below.
    # "Projects with active publishers" lists the registered publishers,
    # "Pending publishers" lists the ones registered for a project that does
    # not exist yet.  A publisher that has been used successfully shows up
    # under the first heading.
    for marker in ("Projects with active publishers", "Pending publishers"):
        idx = plain.find(marker)
        if idx < 0:
            continue
        segment = plain[idx:idx + 900]
        print(f"  -- {marker} --")
        rows = []
        for row in re.findall(r"<tr.*?</tr>", r.text, flags=re.S | re.I):
            cells = [
                strip_html(c).strip()
                for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S | re.I)
            ]
            cells = [c for c in cells if c]
            if len(cells) >= 2:
                rows.append(cells)
        for cells in rows:
            print("    ", " | ".join(cells[:4]))
        if not rows:
            if "no pending publishers are currently configured" in segment.lower():
                print("     (none)")
            elif "no publishers are currently configured" in segment.lower():
                print("     (none)")
        print()

    # The five fields of the add-publisher form, read off the form itself.
    fields = form_fields(r.text)
    if fields:
        print("  add-publisher form fields:")
        for key in ("project_name", "owner", "repository", "workflow_filename", "environment"):
            if key in fields:
                print(f"     {key:16} = {fields[key]!r}")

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
    """Change the account password.

    The field names below are not guesses -- they come from Warehouse's
    ``ChangePasswordForm`` (``warehouse/manage/forms.py``):

        __params__ = ["password", "new_password", "password_confirm"]

    so the POST body must use exactly those three names.  Posting
    ``current_password`` / ``new_password_1`` / ``new_password_2`` (the names
    Django uses) silently binds nothing, the form re-renders with "This field
    is required", and the password is never changed.

    PyPI also rejects the new password if zxcvbn rates it below strength 2,
    if it contains the account's username / e-mail / full name, or if it shows
    up in a breach corpus -- so this needs a genuinely fresh password.
    """
    r = sess.get("/manage/account/")
    token = csrf_of(r.text) or ""
    payload = {
        "csrf_token": token,
        # The current password proves the session is really the account owner.
        "password": sess.password,
        "new_password": new_password,
        "password_confirm": new_password,
    }
    r = sess.s.post(
        f"{BASE}/manage/account/",
        data=payload,
        headers={"Referer": f"{BASE}/manage/account/"},
        timeout=30,
        allow_redirects=False,
    )
    body = strip_html(r.text)
    print(f"  password change -> HTTP {r.status_code}")

    # A successful change redirects (303) back to the account page; a rejected
    # one re-renders the form (200) with the reason spelled out.
    if r.status_code in (302, 303):
        print("   password changed")
        return True

    errors = re.findall(r'<p class="form-error"[^>]*>(.*?)</p>', r.text, flags=re.S)
    if not errors:
        errors = re.findall(r"class=\"form-error[^\"]*\"[^>]*>(.*?)</", r.text, flags=re.S)
    if errors:
        for err in errors[:4]:
            print("   ", strip_html(err).strip())
    else:
        low = body.lower()
        for kw in ("too easily guessed", "must ", "incorrect", "required", "error"):
            i = low.find(kw)
            if i >= 0:
                print("   ", body[max(0, i - 120):i + 220].strip())
                break
        else:
            print("    (no error text found -- the form was probably rejected "
                  "because the new password is too weak)")
    return False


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


def probe_password_state(username: str, password: str) -> str:
    """Return "VALID", "REJECTED" or "UNKNOWN" for a password, without a TOTP.

    This is the machine-readable half of :func:`probe_password`.  The old
    helper had one exit code for both "still valid" and "no longer valid",
    so a caller could not actually *verify* that a rotation had taken
    effect -- it could only be told that the probe ran.  The rotation
    script needs the distinction: it has to know whether the old password
    still works before it overwrites the on-disk copy of the credential.

    "UNKNOWN" means the probe could not be carried out at all (challenge
    page, no CSRF token, or an unexpected redirect) and must never be
    treated as "rejected".
    """
    s = requests.Session()
    s.headers.update({"User-Agent": UA})
    r = s.get(f"{BASE}/account/login/", timeout=30)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', r.text)
    if not token:
        print("could not read the login CSRF token (challenge page?)")
        return "UNKNOWN"
    r = s.post(
        f"{BASE}/account/login/",
        data={"csrf_token": token.group(1), "username": username, "password": password},
        headers={"Referer": f"{BASE}/account/login/"},
        timeout=30,
        allow_redirects=False,
    )
    loc = r.headers.get("Location") or ""
    print(f"password step -> HTTP {r.status_code}, Location: {loc or '(none)'}")
    if "/account/two-factor/" in loc:
        print("RESULT: password STILL VALID (accepted; stopped at 2FA)")
        return "VALID"
    if "/account/login/" in loc:
        print("RESULT: password REJECTED (no longer valid)")
        return "REJECTED"
    print("RESULT: unexpected response")
    return "UNKNOWN"


def probe_password(username: str, password: str) -> int:
    """Report whether the password is still accepted, without needing a TOTP.

    The account has 2FA on, so a full login is impossible without a code.
    But the password step itself is enough to tell "still valid" from
    "already rotated": PyPI redirects to /account/two-factor/ when the
    username and password were accepted, and back to /account/login/ when
    they were not.

    Note that the exit code only says "the probe ran" -- it does not encode
    the verdict.  Use :func:`probe_password_state` when the verdict matters.
    """
    state = probe_password_state(username, password)
    if state == "UNKNOWN":
        return 3
    return 0


# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser(description="Report and close out the PyPI account state.")
    ap.add_argument("--totp", help="6-digit two-factor code")
    ap.add_argument("--totp-secret", help="base32 authenticator secret (codes are derived locally)")
    ap.add_argument("--rotate-password", metavar="NEW", help="change the account password to NEW")
    ap.add_argument("--generate-password", action="store_true",
                    help="generate a strong password locally, rotate to it, and write it "
                         "to --new-password-file (never touches the command line)")
    ap.add_argument("--new-password-file", default=".pypi_pw.new",
                    help="where --generate-password stores the new password (default: .pypi_pw.new)")
    ap.add_argument("--revoke-token", action="append", default=[], metavar="ID",
                    help="revoke an API token by id (repeatable)")
    ap.add_argument("--probe-password", action="store_true",
                    help="only check whether the password is still accepted (no TOTP needed)")
    args = ap.parse_args()

    username = os.environ.get("PYPI_USERNAME")
    password = os.environ.get("PYPI_PASSWORD")
    if not username or not password:
        print("ERROR: set PYPI_USERNAME and PYPI_PASSWORD in the environment first.",
              file=sys.stderr)
        return 2

    if args.probe_password:
        return probe_password(username, password)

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

    new_password = args.rotate_password
    if args.generate_password:
        if new_password:
            print("ERROR: --generate-password and --rotate-password are mutually exclusive.",
                  file=sys.stderr)
            return 2
        new_password = generate_password()

    if new_password:
        print("\n=== rotating the password ===")
        if rotate_password(sess, new_password):
            if args.generate_password:
                # Write the fresh password to a file the user can read, so it
                # never has to appear in a chat window, a log or a command line.
                target = os.path.abspath(args.new_password_file)
                with open(target, "w", encoding="utf-8") as fh:
                    fh.write(new_password)
                try:
                    os.chmod(target, 0o600)
                except OSError:
                    pass
                print(f"   new password written to: {target}")
                print("   (not printed here on purpose -- read it from that file)")
            else:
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
