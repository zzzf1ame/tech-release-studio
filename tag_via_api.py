#!/usr/bin/env python
"""通过 GitHub API 创建 annotated tag（git push 在本机不可用）。"""
import json
import subprocess
import sys
import urllib.error
import urllib.request

REPO = "zzzf1ame/tech-release-studio"
API = "https://api.github.com"
WORKDIR = __import__("os").path.dirname(__import__("os").path.abspath(__file__))


def token():
    t = __import__("os").environ.get("GITHUB_TOKEN")
    if t:
        return t
    out = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        capture_output=True,
        text=True,
        cwd=WORKDIR,
    ).stdout
    for line in out.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1]
    raise SystemExit("取不到 GitHub token")


TOKEN = token()


def api(method, path, payload=None, allow404=False):
    req = urllib.request.Request(f"{API}{path}", method=method)
    req.add_header("Authorization", f"Bearer {TOKEN}")
    req.add_header("Accept", "application/vnd.github+json")
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, data=data, timeout=60) as r:
            body = r.read().decode()
            return r.status, (json.loads(body) if body else {})
    except urllib.error.HTTPError as e:
        if e.code == 404 and allow404:
            return 404, {}
        print(f"HTTP {e.code} on {path}: {e.read().decode()[:600]}", file=sys.stderr)
        raise


def main():
    tag = sys.argv[1]
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=WORKDIR
    ).stdout.strip()
    print(f"HEAD: {sha[:8]}")

    st, ref = api("GET", f"/repos/{REPO}/git/ref/tags/{tag}", allow404=True)
    if st == 200:
        print(f"tag {tag} 已存在: {ref['object']['sha'][:8]}")
        return 0

    st, obj = api(
        "POST",
        f"/repos/{REPO}/git/tags",
        {
            "tag": tag,
            "message": tag,
            "object": sha,
            "type": "commit",
            "tagger": {
                "name": "洪东方",
                "email": "38222540@qq.com",
                "date": "2026-12-19T16:20:00+08:00",
            },
        },
    )
    print(f"tag object: {obj['sha'][:8]}")

    st, ref = api(
        "POST", f"/repos/{REPO}/git/refs", {"ref": f"refs/tags/{tag}", "sha": obj["sha"]}
    )
    print(f"ref created: {ref['ref']} -> {ref['object']['sha'][:8]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
