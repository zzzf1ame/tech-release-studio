#!/usr/bin/env python
"""只读检查 PyPI 账号状态：邮箱验证状态、pending publisher、已存在的 publisher。

凭据从环境变量读取，不写在代码里：

    export PYPI_USERNAME=your-name
    export PYPI_PASSWORD=...
    python check_pypi_account_state.py
"""
import os
import re
import sys

import requests

BASE = "https://pypi.org"


def strip_html(html):
    text = re.sub(r"<script.*?</script>", " ", html, flags=re.S)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text)


def main():
    username = os.environ.get("PYPI_USERNAME")
    password = os.environ.get("PYPI_PASSWORD")
    if not username or not password:
        print(
            "用法: export PYPI_USERNAME=... PYPI_PASSWORD=... && "
            "python check_pypi_account_state.py",
            file=sys.stderr,
        )
        return 2

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})

    resp = session.get(f"{BASE}/account/login/", timeout=30)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', resp.text).group(1)
    resp = session.post(
        f"{BASE}/account/login/",
        data={"csrf_token": token, "username": username, "password": password},
        headers={"Referer": f"{BASE}/account/login/"},
        timeout=30,
        allow_redirects=False,
    )
    print("login status:", resp.status_code, "->", resp.headers.get("Location"))

    resp = session.get(f"{BASE}/account/two-factor/", timeout=30)
    if "/account/two-factor/" in resp.url:
        print("!! 该账号启用了 2FA，需要 TOTP")
        return 3

    resp = session.get(f"{BASE}/manage/account/publishing/", timeout=30)
    print("publishing page:", resp.status_code, resp.url)
    if "/account/login/" in resp.url:
        print("!! 未登录")
        return 4

    plain = strip_html(resp.text)
    for marker in ("Pending publishers", "Your publishers", "pending publisher"):
        idx = plain.find(marker)
        if idx >= 0:
            print(f"---- section: {marker} ----")
            print(plain[idx: idx + 700])
            print()

    resp = session.get(f"{BASE}/manage/account/", timeout=30)
    plain = strip_html(resp.text)
    for marker in ("Email address", "unverified", "Verified", "pending"):
        for m in re.finditer(marker, plain, re.I):
            seg = plain[max(0, m.start() - 150): m.start() + 350]
            if "email" in seg.lower() or "verif" in seg.lower():
                print(f"---- account snippet ({marker}) ----")
                print(seg)
                print()
                break
    return 0


if __name__ == "__main__":
    sys.exit(main())
