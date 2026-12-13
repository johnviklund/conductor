#!/usr/bin/env python3
"""Stands in for gh api and gh pr ready, the gh commands jflow.py runs: issues, comments and pull requests kept in
GH_STATE. Each call appends [argv, JFLOW_GH_LOCAL] to GH_LOG when that is set, so a test sees who called gh.

GH_STATE is a JSON file: nwo, private, issues ({number: {title}}; GET issues/N returns one), pulls ([{number, head, draft, body}]),
comments ({number: [comment]}). Every comment is by the gh user, "me". labels_down makes every labels call fail with HTTP 503.
"""
import json
import os
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path

state_path, args = os.environ["GH_STATE"], sys.argv[1:]
if os.environ.get("GH_LOG"):
    with open(os.environ["GH_LOG"], "a") as f:
        f.write(json.dumps([args, os.environ.get("JFLOW_GH_LOCAL")]) + "\n")
if args[:2] == ["auth", "status"]:
    failed = os.environ.get("FAKE_GH_AUTH_FAIL") or (
        Path(state_path).exists() and json.loads(Path(state_path).read_text()).get("auth_fail"))
    if failed:
        sys.exit(print("You are not logged into any GitHub hosts. To log in, run: gh auth login", file=sys.stderr) or 1)
    print("github.com\n  Logged in to github.com account me")
    sys.exit(0)
s = json.load(open(state_path))
if args[:2] == ["pr", "ready"]:
    if s.get("fail_pr_ready"):
        s["fail_pr_ready"] = False
        json.dump(s, open(state_path, "w"))
        sys.exit(print("gh: transient pr ready error", file=sys.stderr) or 1)
    next(p for p in s["pulls"] if p["number"] == int(args[2]))["draft"] = False
    json.dump(s, open(state_path, "w"))
    sys.exit(0)


def origin_ref_sha(ref):
    res = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True)
    if res.returncode == 0:
        url = res.stdout.strip()
        if url and Path(url).is_dir():
            rev = subprocess.run(["git", "-C", url, "rev-parse", "--verify", "-q", f"refs/heads/{ref}"],
                                 capture_output=True, text=True)
            if rev.returncode == 0 and rev.stdout.strip():
                return rev.stdout.strip()
    rev = subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], capture_output=True, text=True)
    return rev.stdout.strip() if rev.returncode == 0 else None


def pr_view(p):
    head = p.get("head")
    if isinstance(head, dict):
        head_out = dict(head)
        if "sha" not in head_out:
            head_out["sha"] = origin_ref_sha(head_out.get("ref") or "")
        if "repo" not in head_out:
            head_out["repo"] = {"full_name": s["nwo"]}
    else:
        ref = head or ""
        sha = p["head_sha"] if "head_sha" in p else origin_ref_sha(ref)
        repo = ({"full_name": p["head_repo"]} if p["head_repo"] else None) if "head_repo" in p else {"full_name": s["nwo"]}
        head_out = {"ref": ref, "sha": sha, "repo": repo}
    base = p.get("base")
    if isinstance(base, dict):
        base_out = dict(base)
        base_out.setdefault("repo", {"full_name": s["nwo"]})
    else:
        base_out = {"ref": base or "main", "repo": {"full_name": s["nwo"]}}
    view = dict(p)
    view["state"] = p.get("state", "open")
    view["merged"] = bool(p.get("merged") or p.get("merged_at"))
    view["merged_at"] = p.get("merged_at")
    view["draft"] = p.get("draft", True)
    view["head"] = head_out
    view["base"] = base_out
    return view


path = args[1].split("?")[0].replace("{owner}/{repo}", s["nwo"])
query = dict(q.split("=", 1) for q in (args[1].split("?") + [""])[1].split("&") if q)
body = json.loads(sys.stdin.read()) if "--input" in args else None
m = re.fullmatch(r"repos/([^/]+/[^/]+)(?:/(issues|pulls)(?:/(\d+)(/comments|/timeline|/labels(?:/(.+))?)?)?)?", path)
method = args[args.index("-X") + 1] if "-X" in args else "GET"
if path == "user":
    user = s.get("user", "me")
    out = {"login": user} if user else {}
elif not m or m[1] != s["nwo"]:
    sys.exit(print("gh: Not Found (HTTP 404)", file=sys.stderr) or 1)
elif not m[2]:
    out = {"full_name": s["nwo"], "private": s["private"]}
elif m[2] == "pulls" and method == "POST":
    if s.get("fail_pr_create"):
        s["fail_pr_create"] = False
        json.dump(s, open(state_path, "w"))
        sys.exit(print("gh: transient pr create error", file=sys.stderr) or 1)
    # Pull request 7, as the fixtures' runs on issue 3 expect.
    out = dict(body, number=max([6] + [p["number"] for p in s["pulls"]]) + 1, head=body["head"].split(":")[-1])
    s["pulls"].append(out)
elif m[2] == "pulls" and m[3]:
    p = next(p for p in s["pulls"] if p["number"] == int(m[3]))
    if method == "PATCH":
        p.update(body)
    out = pr_view(p)
elif m[2] == "pulls":
    out = []
    for p in s["pulls"]:
        view = pr_view(p)
        head_repo = view["head"].get("repo")
        owner = head_repo["full_name"].split("/")[0] if isinstance(head_repo, dict) and head_repo.get("full_name") else ""
        if p.get("match_head_query") or not query.get("head") or f"{owner}:{view['head']['ref']}" == query.get("head"):
            out.append(view)
elif m[4] == "/timeline":
    out = s.get("timeline", {}).get(m[3], [])
elif m[4] and m[4].startswith("/labels") and s.get("labels_down"):
    sys.exit(print("HTTP 503: label service unavailable", file=sys.stderr) or 1)
elif m[4] and m[4].startswith("/labels"):
    issue = s["issues"][m[3]]
    labels = issue.setdefault("labels", [])
    if method == "POST":
        for name in (body or {}).get("labels", []):
            if name not in labels:
                labels.append(name)
        out = [{"name": l} for l in labels]
    elif method == "DELETE" and m[5]:
        name = urllib.parse.unquote(m[5])
        if name not in labels:
            sys.exit(print("gh: Not Found (HTTP 404)", file=sys.stderr) or 1)
        labels.remove(name)
        out = [{"name": l} for l in labels]
    else:
        out = [{"name": l} for l in labels]
elif m[4]:
    out = s["comments"].setdefault(m[3], [])
    if body is not None:
        if s.get("fail_comment_post"):
            s["fail_comment_post"] = False
            json.dump(s, open(state_path, "w"))
            sys.exit(print("gh: transient comment post error", file=sys.stderr) or 1)
        n = sum(map(len, s["comments"].values())) + 1
        out.append({"id": n, "created_at": "2026-01-01T00:%02d:00Z" % n, "body": body["body"], "user": {"login": "me"}})
        out = out[-1]
elif m[3]:
    out = dict(s["issues"][m[3]], number=int(m[3]))
else:
    out = [dict(i, number=int(k)) for k, i in s["issues"].items()]
json.dump(s, open(state_path, "w"))
print(json.dumps(out))
