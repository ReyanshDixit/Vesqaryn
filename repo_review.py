"""Bounded GitHub reads and a disposable local review exercise."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import uuid

from planner import require


HOST = "api.github.com"
TOKEN_ENV = "VESQ_GITHUB_READ_TOKEN"
LIMIT = 262144


def register(commands):
    sub = commands.add_parser("repo").add_subparsers(dest="repo_action", required=True)
    sub.add_parser("demo", help="Build and test a generated fixture in a temporary Git worktree")
    review = sub.add_parser("inspect", help="Read selected metadata, issue status and CI from api.github.com")
    review.add_argument("repository")
    review.add_argument("--issue", type=int, required=True)


def handle(a, cfg):
    require("repo" not in cfg.get("deny", []), "repository workflows disabled")
    if a.repo_action == "demo":
        return demo()
    require(a.repo_action == "inspect", "unknown repository workflow")
    return inspect_repository(cfg.get("github"), a.repository, a.issue)


def _object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate GitHub response key")
        result[key] = value
    return result


def _get(path, key, deadline):
    remaining = deadline - time.monotonic()
    require(remaining > 0, "GitHub read deadline")
    client = http.client.HTTPSConnection(HOST, timeout=min(remaining, 8))
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Vesqaryn-read"}
    if key:
        headers["Authorization"] = "Bearer " + key
    try:
        client.request("GET", path, headers=headers)
        response = client.getresponse()
        require(response.status == 200, "GitHub read denied or unavailable")
        raw = bytearray()
        while True:
            require(time.monotonic() < deadline, "GitHub read deadline")
            part = response.read1(min(8192, LIMIT + 1 - len(raw)))
            if not part:
                break
            raw.extend(part)
            require(len(raw) <= LIMIT, "GitHub response too large")
        require(not response.length, "truncated GitHub response")
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_object)
        require(type(value) is dict, "GitHub object required")
        return value
    except (OSError, http.client.HTTPException, UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("GitHub read failed") from None
    finally:
        client.close()


def inspect_repository(policy, repo, issue):
    require(isinstance(policy, dict) and set(policy) <= {"repository","allow_read","key_env"}
            and policy.get("allow_read") is True and policy.get("repository") == repo,
            "select one readable GitHub repository in config")
    require(isinstance(repo, str) and re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}", repo)
        and repo.split("/")[1] not in (".", ".."), "invalid GitHub repository")
    require(type(issue) is int and 1 <= issue <= 2147483647, "invalid issue number")
    key = None
    if "key_env" in policy:
        require(policy["key_env"] == TOKEN_ENV, "unapproved GitHub credential source")
        key = os.getenv(TOKEN_ENV)
        require(key and re.fullmatch(r"[A-Za-z0-9_-]{20,256}", key), "missing or invalid GitHub token")
    root = "/repos/" + repo
    deadline = time.monotonic() + 20
    metadata = _get(root, key, deadline)
    rid = metadata.get("id")
    require(metadata.get("full_name") == repo and type(rid) is int and rid > 0
            and type(metadata.get("private")) is bool, "repository identity changed")
    ticket = _get(root + "/issues/" + str(issue), key, deadline)
    require(ticket.get("number") == issue and ticket.get("repository_url") == "https://" + HOST + root
            and ticket.get("state") in ("open", "closed") and "pull_request" not in ticket,
            "issue identity changed")
    runs = _get(root + "/actions/runs?per_page=5", key, deadline).get("workflow_runs")
    require(type(runs) is list and len(runs) <= 5, "invalid workflow runs")
    ci = []
    for run in runs:
        require(isinstance(run, dict) and isinstance(run.get("repository"), dict)
                and run["repository"].get("id") == rid and type(run.get("id")) is int
                and run["id"] > 0 and isinstance(run.get("head_sha"), str)
                and re.fullmatch("[a-f0-9]{40}", run["head_sha"]), "workflow identity changed")
        status = run.get("status")
        conclusion = run.get("conclusion")
        require(status in ("requested","queued","pending","waiting","in_progress","completed")
                and conclusion in (None,"success","failure","cancelled","timed_out","skipped",
                                   "action_required","neutral","stale","startup_failure"),
                "unsupported workflow status")
        ci.append(dict(run=run["id"], head=run["head_sha"], status=status, conclusion=conclusion))
    return dict(trace_id=uuid.uuid4().hex, destination=HOST, repository=repo, id=rid,
                private=metadata["private"], issue=issue, state=ticket["state"], runs=ci)


BROKEN = "int total(int a, int b) { return a - b; }\n"
FIXED = "int total(int a, int b) { return a + b; }\n"
TEST = """int total(int, int);
int main(void) {
    if (total(2, 3) != 5) return 11;
    if (total(-2, 3) != 1) return 12;
    return 0;
}
"""


def demo():
    git = shutil.which("git")
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    require(git and cc, "repo demo needs Git and a C compiler (cc, gcc or clang)")
    branch = "feature/fix-total"
    trace = uuid.uuid4().hex
    records = []
    deadline = time.monotonic() + 90
    with tempfile.TemporaryDirectory(prefix="vesq-review-") as folder:
        root = Path(folder).resolve()
        main, work = root / "main", root / "review"
        main.mkdir()
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "PATH", "PATHEXT") if k in os.environ}
        env.update(HOME=folder, USERPROFILE=folder, TEMP=folder, TMP=folder, TMPDIR=folder,
                   LC_ALL="C", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", GIT_ATTR_NOSYSTEM="1",
                   GIT_AUTHOR_NAME="Fixture", GIT_COMMITTER_NAME="Fixture",
                   GIT_AUTHOR_EMAIL="fixture@example.invalid", GIT_COMMITTER_EMAIL="fixture@example.invalid")

        def run(cwd, exe, *args, expected=0):
            left = deadline - time.monotonic()
            require(left > 0, "repository demo deadline")
            try:
                p = subprocess.run([exe, *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                   capture_output=True, timeout=min(20, left))
            except (subprocess.TimeoutExpired, OSError):
                raise ValueError("repository demo command unavailable or timed out") from None
            require(p.returncode == expected, "repository demo failed at command " + str(len(records)+1))
            records.append(dict(cwd=cwd.name, argv=[Path(exe).name, *args], expected=expected,
                                observed=p.returncode))
            return p.stdout.decode("utf-8", "replace").replace("\r\n", "\n")

        versions = dict(git=run(main, git, "--version").splitlines()[0],
                        compiler=run(main, cc, "--version").splitlines()[0])
        run(main, git, "init", "--template=", "--initial-branch=main")
        (main / "total.c").write_bytes(BROKEN.encode())
        (main / "test.c").write_bytes(TEST.encode())
        run(main, git, "add", "--", "total.c", "test.c")
        run(main, git, "commit", "-m", "Reproduce incorrect addition")
        base = run(main, git, "rev-parse", "HEAD").strip()
        run(main, git, "worktree", "add", "-b", branch, "../review", base)
        require(run(work, git, "branch", "--show-current").strip() == branch
                and run(work, git, "rev-parse", "HEAD").strip() == base, "worktree binding failed")
        flags = ["-std=c11", "-Wall", "-Wextra", "-Wconversion", "-Werror"]
        for name, source, code in [("red", BROKEN, 11), ("green", FIXED, 0)]:
            if name == "green":
                (work / "total.c").write_bytes(FIXED.encode())
            require((work / "total.c").read_bytes() == source.encode()
                    and (work / "test.c").read_bytes() == TEST.encode(), "unexpected fixture bytes")
            run(work, cc, *flags, "-fsyntax-only", "total.c", "test.c")
            binary = name + (".exe" if os.name == "nt" else "")
            run(work, cc, *flags, "total.c", "test.c", "-o", "../" + binary)
            run(work, root / binary, expected=code)
        run(work, git, "diff", "--check")
        require(run(work, git, "status", "--porcelain") == " M total.c\n", "unexpected patch scope")
        diff = run(work, git, "diff", "--no-ext-diff", "--", "total.c")
        require("-" + BROKEN + "+" + FIXED in diff, "patch does not repair addition")
        run(work, git, "commit", "-m", "Add operands in total", "--", "total.c")
        head = run(work, git, "rev-parse", "HEAD").strip()
        require(head != base and run(work, git, "rev-parse", "HEAD^").strip() == base
                and run(work, git, "diff", base, head) == diff
                and not run(work, git, "status", "--porcelain")
                and not run(main, git, "remote"), "unverified feature commit")
        run(main, git, "worktree", "remove", "../review")
        require(not work.exists() and run(main, git, "rev-parse", "HEAD").strip() == base
                and not run(main, git, "status", "--porcelain"), "main modified by demo")
    require(not root.exists(), "demo cleanup failed")
    return dict(trace_id=trace, base=base, head=head, branch=branch, commands=records,
                versions=versions, diff=diff, diff_sha256=hashlib.sha256(diff.encode()).hexdigest(),
                diagnosis="total(2,3) failed the expected sum check (exit 11)",
                cleaned=True, remote_write=False, state="local_diff_for_review")
