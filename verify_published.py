"""End-to-end verification of the published tech-release-studio package.

Installs from PyPI into a clean venv and checks version, metadata and
classification behaviour of the *published* artifact (not the working tree).

The classification check builds a throwaway git repo with one commit per
category -- including the Chinese subject that v0.3.1 fixed -- and runs the
installed `trs analyze` against it, so the whole published code path is
exercised rather than just an internal helper.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
VENV = HERE / ".vfy"
PY = VENV / "Scripts" / "python.exe"

if not PY.exists():
    raise SystemExit(f"venv python not found: {PY}")


def run(code: str) -> str:
    """Run python code with the venv interpreter, isolated from the source tree."""
    r = subprocess.run([str(PY), "-c", code], capture_output=True, text=True, cwd=tempfile.gettempdir())
    if r.returncode != 0:
        print(r.stdout)
        print(r.stderr, file=sys.stderr)
        raise SystemExit(f"failed (rc={r.returncode})")
    return r.stdout.strip()


print("=== installed version / CLI ===")
print(run("import tech_release_studio as t; print('module version:', t.__version__)"))

print()
print("=== metadata of the published distribution ===")
print(run(
    "from importlib.metadata import metadata;"
    "m=metadata('tech-release-studio');"
    "print('Name       :', m['Name']);"
    "print('Version    :', m['Version']);"
    "print('AuthorEmail:', m['Author-email']);"
    "print('Keywords   :', m['Keywords']);"
    "print('ReqPython  :', m['Requires-Python']);"
    "print('ProjectURL :', m.get_all('Project-URL'))"
))

# --- build a throwaway repo with one commit per category -------------------
COMMITS = [
    ("feat: add new module", "feat"),
    ("fix: correct error handling", "fix"),
    ("test: add unit tests", "test"),
    ("docs: update readme", "docs"),
    ("chore: bump dependencies", "chore"),
    ("增加折扣计算的单元测试用例", "test"),  # the case v0.3.1 fixed
]

repo = Path(tempfile.mkdtemp(prefix="trs_verify_repo_"))
try:
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

    def git(*args: str) -> str:
        r = subprocess.run(["git", *args], cwd=repo, env=env,
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise SystemExit(f"git {args} failed: {r.stderr}")
        return r.stdout.strip()

    git("init", "-q", "-b", "main")
    (repo / "base.txt").write_text("base\n")
    git("add", "-A")
    git("commit", "-q", "-m", "chore: initial import")
    base = git("rev-parse", "HEAD")

    for subject, _ in COMMITS:
        (repo / "f.txt").write_text(subject + "\n")
        git("add", "-A")
        git("commit", "-q", "-m", subject)

    print()
    print("=== classification via installed `trs analyze --format json` ===")
    r = subprocess.run(
        [str(PY), "-m", "tech_release_studio", "analyze",
         "--base", base, "--head", "HEAD",
         "--repo", str(repo), "--format", "json"],
        capture_output=True, text=True, cwd=tempfile.gettempdir(), env=env,
    )
    if r.returncode != 0:
        print(r.stdout)
        print(r.stderr, file=sys.stderr)
        raise SystemExit("trs analyze failed")
    data = json.loads(r.stdout)

    # `commits` is a list of {message, subject, category, scope, breaking}
    commits = data.get("commits") or []
    print("  payload keys:", ", ".join(sorted(data.keys())))
    ok = 0
    for subject, expected in COMMITS:
        hit = next((c for c in commits if c.get("message") == subject), None)
        got = hit.get("category") if hit else None
        good = got == expected
        ok += good
        print(("  OK   " if good else "  FAIL "), f"{subject!r:34} -> {got} (expect {expected})")
    print(f"  passed {ok}/{len(COMMITS)}")
    if ok != len(COMMITS):
        raise SystemExit("classification regression detected in the published package")
finally:
    shutil.rmtree(repo, ignore_errors=True)
