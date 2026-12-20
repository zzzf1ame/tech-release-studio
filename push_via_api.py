#!/usr/bin/env python
"""通过 GitHub Git Data API 推送提交（绕过本机 git 传输层的 schannel 故障）。

本地 git push 在本机会报 "Recv failure: Connection was reset"，所以改走 API：
用 Git Data API 逐个重建本地 commit（保留历史与提交信息），再更新远端 ref。

用法：
    python push_via_api.py [--dry-run]
    python push_via_api.py --realign-only    # 只把本地 main 对齐到远端
"""
import base64
import json
import os
import subprocess
import sys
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
    dry_run = "--dry-run" in sys.argv

    # 先同步 origin/main，否则 rev-list 会把已经推上去的提交也算成"待推送"。
    # fetch 失败不致命——下面的 API 路径不依赖本地 origin/main。
    subprocess.run(["git", "fetch", "origin", "main"], cwd=WORKDIR,
                   capture_output=True, text=True)

    # 待推送的本地提交（从 origin/main 之后开始，最旧在前）
    revs = git("rev-list", "--reverse", "origin/main..HEAD").splitlines()
    if not revs:
        print("没有需要推送的提交")
        return 0

    st, ref = api("GET", f"/repos/{REPO}/git/ref/heads/main")
    parent_sha = ref["object"]["sha"]
    print(f"远端 main: {parent_sha[:8]}  待推送 {len(revs)} 个提交")

    # 本地 SHA -> 远端 SHA。本地提交在远端并不存在，父提交要换算成
    # 刚推送上去的那个 SHA，否则下一轮的 GET /git/commits/<local-sha> 会 404。
    sha_map = {}

    for index, sha in enumerate(revs):
        subject = git("log", "-1", "--pretty=%s", sha)
        message = git("log", "-1", "--pretty=%B", sha)
        parent_of = git("rev-parse", f"{sha}~1")

        if index == 0:
            # 第一个提交的基准直接取远端 main：走 API 重建的提交，本地 SHA
            # 和远端 SHA 不同（同一棵树、不同对象），拿本地父提交的 SHA 去
            # 查远端会 404。远端 main 就是它本地父提交的对应物。
            parent_of_remote = parent_sha
        else:
            parent_of_remote = sha_map.get(parent_of, parent_of)

        # 基准 tree 取自父提交：父提交要么已在远端，要么是本轮刚推送的提交
        st, parent_commit = api("GET", f"/repos/{REPO}/git/commits/{parent_of_remote}")
        base_tree = parent_commit["tree"]["sha"]

        # 只取这个提交相对其父提交的文件变化
        diff = git("diff", "--name-status", parent_of, sha)
        if not diff:
            print(f"  {sha[:8]} 空提交，跳过: {subject}")
            continue

        tree_entries = []
        for line in diff.splitlines():
            parts = line.split("\t")
            status, path = parts[0], parts[-1]
            if status.startswith("D"):
                tree_entries.append(
                    {"path": path, "mode": "100644", "type": "blob", "sha": None}
                )
                print(f"    删除 {path}")
                continue
            content = open(os.path.join(WORKDIR, path), "rb").read()
            # 仓库统一用 LF（见 .gitattributes）。Windows 上 checkout 会把
            # 工作树改成 CRLF，直接把磁盘字节传上去会把 CRLF 写进 blob。
            content = content.replace(b"\r\n", b"\n")
            st, blob = api(
                "POST",
                f"/repos/{REPO}/git/blobs",
                {"content": base64.b64encode(content).decode(), "encoding": "base64"},
            )
            tree_entries.append(
                {"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]}
            )
            print(f"    {status} {path}")

        st, new_tree = api(
            "POST",
            f"/repos/{REPO}/git/trees",
            {"base_tree": base_tree, "tree": tree_entries},
        )

        # 保留原作者与提交时间（从本地 git 读，远端尚无此提交）
        author = {
            "name": git("log", "-1", "--pretty=%an", sha),
            "email": git("log", "-1", "--pretty=%ae", sha),
            "date": git("log", "-1", "--pretty=%aI", sha),
        }
        st, new_commit = api(
            "POST",
            f"/repos/{REPO}/git/commits",
            {
                "message": message,
                "tree": new_tree["sha"],
                "parents": [parent_sha],
                "author": author,
                "committer": author,
            },
        )
        parent_sha = new_commit["sha"]
        sha_map[sha] = parent_sha
        print(f"  {sha[:8]} -> {parent_sha[:8]}  {subject}")

    if dry_run:
        print("dry-run：未更新远端 ref")
        return 0

    api(
        "PATCH",
        f"/repos/{REPO}/git/refs/heads/main",
        {"sha": parent_sha, "force": False},
    )
    print(f"\nmain 已更新 -> {parent_sha}")
    print(parent_sha)
    return 0


def realign():
    """把本地 main 对齐到远端 main。

    走 API 重建的提交，本地与远端是**不同的 git 对象**（内容相同、SHA 不同）。
    不对齐的话，下一轮 `rev-list origin/main..HEAD` 会把已经推上去的提交
    再算一遍，导致重复推送。

    只有在两边的 tree 完全一致时才 reset，保证工作区内容不丢。
    """
    subprocess.run(["git", "fetch", "origin", "main"], cwd=WORKDIR,
                   capture_output=True, text=True)
    try:
        local_tree = git("rev-parse", "HEAD^{tree}")
        remote_tree = git("rev-parse", "origin/main^{tree}")
    except subprocess.CalledProcessError:
        print("realign：取不到 tree，跳过")
        return 1
    if local_tree != remote_tree:
        print(f"realign：本地与远端内容不一致，跳过\n"
              f"  local  tree {local_tree[:8]}\n"
              f"  remote tree {remote_tree[:8]}")
        return 1
    head = git("rev-parse", "HEAD")
    remote = git("rev-parse", "origin/main")
    if head == remote:
        print("realign：本地已与远端一致")
        return 0
    subprocess.run(["git", "reset", "--hard", "origin/main"], cwd=WORKDIR,
                   check=True, capture_output=True, text=True)
    print(f"realign：本地 main {head[:8]} -> {remote[:8]}（内容一致，仅 SHA 归位）")
    return 0


if __name__ == "__main__":
    if "--realign-only" in sys.argv:
        sys.exit(realign())
    sys.exit(main())
