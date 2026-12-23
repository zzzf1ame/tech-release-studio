"""Rotate the PyPI password without the password ever touching a command line.

Usage (from the repository root):

    python rotate_pypi_password.py --totp 123456

The TOTP code is the only thing that appears on the command line.  The old
password is read from .pypi_pw and the new password is read from
.pypi_pw.new; both files are gitignored.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import close_pypi_account as cpa


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--totp", required=True, help="current 6-digit TOTP code")
    args = ap.parse_args()

    with open(os.path.join(HERE, ".pypi_pw"), encoding="utf-8") as fh:
        old_password = fh.read().strip()
    with open(os.path.join(HERE, ".pypi_pw.new"), encoding="utf-8") as fh:
        new_password = fh.read().strip()

    os.environ["PYPI_USERNAME"] = "zzzf1ame"
    os.environ["PYPI_PASSWORD"] = old_password

    sess = cpa.PyPISession("zzzf1ame", old_password)
    sess.totp = args.totp
    status = sess.login()
    if status != "ok":
        print("ERROR:", status, file=sys.stderr)
        return 3
    print("logged in\n")

    cpa.report_account(sess)
    cpa.report_publishers(sess)
    cpa.report_tokens(sess)

    print("\n=== rotating the password ===")
    if not cpa.rotate_password(sess, new_password):
        print("  the password was NOT changed; check the message above.", file=sys.stderr)
        return 4
    print("  password changed")

    # The old password is now dead; replace it so a later probe reflects reality.
    with open(os.path.join(HERE, ".pypi_pw"), "w", encoding="utf-8") as fh:
        fh.write(new_password)
    try:
        os.chmod(os.path.join(HERE, ".pypi_pw"), 0o600)
    except OSError:
        pass
    print("  .pypi_pw now holds the new password")

    print("\n=== verifying the old password is rejected ===")
    rc = cpa.probe_password("zzzf1ame", old_password)
    if rc != 0:
        print("  probe could not run", file=sys.stderr)
        return rc
    return 0


if __name__ == "__main__":
    sys.exit(main())
