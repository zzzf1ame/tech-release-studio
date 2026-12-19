#!/usr/bin/env python
"""创建 GitHub Release（触发 publish-pypi.yml），并等待 workflow 完成。

用法：python release_via_api.py <tag> <release-notes-file>
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

REPO = "zzzf1ame/tech-release-studio"
API = "https://api.github.com"
WORKDIR = os.path.dirname(os.path.abspath(__file__))


def token():
    t = os.environ.get("GITHUB_TOKEN")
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


def api(method, path, payload=None):
    req = urllib.request.Request(f"{API}{path}", method=method)
    req.add_header("Authorization", f"Bearer {TOKEN}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, data=data, timeout=60) as r:
            body = r.read().decode()
            return r.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        print(f"HTTP {e.code} on {path}: {body[:800]}", file=sys.stderr)
        raise


def git(*args):
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, cwd=WORKDIR, check=True
    ).stdout.strip()


def main():
    tag = sys.argv[1]
    notes_path = sys.argv[2]
    notes = open(notes_path, encoding="utf-8").read()
    target = git("rev-parse", "HEAD")

    # 1. 打 tag 并推上去（tag 对象用 API 传，本机 git 推不动）
    st, ref = api("GET", f"/repos/{REPO}/git/ref/tags/{tag}")
    print(f"tag {tag} 已存在: {ref['object']['sha'][:8]}")
    target_sha = ref["object"]["sha"]
    if ref["object"]["type"] == "tag":
        st, tag_obj = api("GET", f"/repos/{REPO}/git/tags/{target_sha}")
        target_sha = tag_obj["object"]["sha"]

    if target_sha != target:
        raise SystemExit(f"tag {tag} 指向 {target_sha[:8]}，与 HEAD {target[:8]} 不一致")

    # 2. 建 Release
    payload = {
        "tag_name": tag,
        "target_commitish": "main",
        "name": tag,
        "body": notes,
        "draft": False,
        "prerelease": False,
        "generate_release_notes": False,
    }
    st, release = api("POST", f"/repos/{REPO}/releases", payload)
    print(f"Release created: {release['html_url']}  (id={release['id']})")

    # 3. 等 workflow
    run_id = ""
    for _ in range(15):
        time.sleep(4)
        st, runs = api(
            "GET",
            f"/repos/{REPO}/actions/runs?event=release&per_page=5",
        )
        for r in runs.get("workflow_runs", []):
            if r["head_branch"] == tag:
                run_id = r["id"]
                break
        if run_id:
            break
    if not run_id:
        print("没找到 workflow 运行，稍后手动查")
        return 1
    print(f"workflow run id={run_id}")

    for i in range(1, 31):
        st, run = api("GET", f"/repos/{REPO}/actions/runs/{run_id}")
        status, conclusion = run["status"], run["conclusion"]
        print(f"  [{i}] {status} {conclusion}")
        if status == "completed":
            if conclusion != "success":
                st, jobs = api("GET", f"/repos/{REPO}/actions/runs/{run_id}/jobs")
                for j in jobs.get("jobs", []):
                    for s in j.get("steps", []):
                        if s["conclusion"] not in ("success", "skipped", None):
                            print(f"    FAILED STEP: {s['name']} => {s['conclusion']}")
                return 2
            return 0
        time.sleep(10)
    print("等待超时")
    return 3


if __name__ == "__main__":
    sys.exit(main())
