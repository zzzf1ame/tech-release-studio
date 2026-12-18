#!/usr/bin/env python
"""为 PyPI 账号完成 2FA 登录，并提交 Trusted Publisher 配置。

凭据从环境变量读取，不写在代码里：

    export PYPI_USERNAME=your-name
    export PYPI_PASSWORD=...
    export PYPI_TOTP_SECRET=BASE32SECRET      # 启用 2FA 时 PyPI 给的那个
    python configure_pypi_publisher.py \\
        <项目名> <owner> <仓库> <workflow.yml> <environment>

TOTP secret 可从 https://pypi.org/manage/account/totp-provision 查看；
若已启用 2FA，PyPI 不会再次显示，需用之前保存的值。
"""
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


def totp(secret: str, offset: int = 0) -> str:
    key = base64.b32decode(secret)
    counter = int(time.time()) // 30 + offset
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    idx = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[idx : idx + 4])[0] & 0x7FFFFFFF
    return "%06d" % (code % 1000000)


def csrf_of(html: str) -> str:
    match = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    if not match:
        raise RuntimeError("页面里找不到 csrf_token")
    return match.group(1)


def login(session: requests.Session) -> None:
    username = os.environ["PYPI_USERNAME"]
    password = os.environ["PYPI_PASSWORD"]

    resp = session.get(f"{BASE}/account/login/", timeout=30)
    session.post(
        f"{BASE}/account/login/",
        data={
            "csrf_token": csrf_of(resp.text),
            "username": username,
            "password": password,
        },
        headers={"Referer": f"{BASE}/account/login/"},
        timeout=30,
        allow_redirects=False,
    )

    resp = session.get(f"{BASE}/account/two-factor/", timeout=30)
    if "/account/two-factor/" not in resp.url:
        return

    secret = os.environ.get("PYPI_TOTP_SECRET")
    if not secret:
        raise RuntimeError(
            "该账号启用了 2FA，需要设置 PYPI_TOTP_SECRET 环境变量"
        )

    for _ in range(3):
        resp = session.post(
            resp.url,
            data={"csrf_token": csrf_of(resp.text), "totp_value": totp(secret)},
            headers={"Referer": resp.url},
            timeout=30,
            allow_redirects=False,
        )
        if resp.status_code in (302, 303) and "two-factor" not in (
            resp.headers.get("Location") or ""
        ):
            return
        time.sleep(2)
    raise RuntimeError("2FA 验证未通过")


def add_publisher(
    session: requests.Session,
    project: str,
    owner: str,
    repository: str,
    workflow: str,
    environment: str,
) -> None:
    url = f"{BASE}/manage/account/publishing/"
    resp = session.get(url, timeout=30)

    resp = session.post(
        url,
        data={
            "csrf_token": csrf_of(resp.text),
            "project_name": project,
            "owner": owner,
            "repository": repository,
            "workflow_filename": workflow,
            "environment": environment,
        },
        headers={"Referer": url},
        timeout=30,
        allow_redirects=False,
    )
    print("POST ->", resp.status_code, resp.headers.get("Location") or "")

    resp = session.get(url, timeout=30)
    plain = re.sub(r"<[^>]+>", " ", resp.text)
    plain = re.sub(r"\s+", " ", plain)
    if project in plain and repository in plain:
        print(f"OK: {project} / {owner} / {repository} / {workflow} / {environment}")
    else:
        print("未在页面上确认，请人工核对")


def main() -> int:
    if len(sys.argv) < 6:
        print(
            "用法: python configure_pypi_publisher.py "
            "<项目名> <owner> <仓库> <workflow.yml> <environment>",
            file=sys.stderr,
        )
        return 2
    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0"})
    login(session)
    add_publisher(session, *sys.argv[1:6])
    return 0


if __name__ == "__main__":
    sys.exit(main())
