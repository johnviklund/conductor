#!/usr/bin/env python3
"""Stands in for gh api and gh pr ready, the gh commands jflow.py runs: issues, comments and pull requests kept in
GH_STATE. Each call appends [argv, JFLOW_GH_LOCAL] to GH_LOG when that is set, so a test sees who called gh.

GH_STATE is a JSON file: nwo, private, issues ({number: {title}}; GET issues/N returns one), pulls ([{number, head, draft, body}]),
comments ({number: [comment]}). Every comment is by the gh user, "me".
"""
import json
import os
import re
import sys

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
    next(p for p in s["pulls"] if p["number"] == int(args[2]))["draft"] = False
    json.dump(s, open(state_path, "w"))
    sys.exit(0)
path = args[1].split("?")[0].replace("{owner}/{repo}", s["nwo"])
query = dict(q.split("=", 1) for q in (args[1].split("?") + [""])[1].split("&") if q)
body = json.loads(sys.stdin.read()) if "--input" in args else None
m = re.fullmatch(r"repos/([^/]+/[^/]+)(?:/(issues|pulls)(?:/(\d+)(/comments|/timeline)?)?)?", path)
method = args[args.index("-X") + 1] if "-X" in args else "GET"
if path == "user":
    out = {"login": "me"}
elif not m or m[1] != s["nwo"]:
    sys.exit(print("gh: Not Found (HTTP 404)", file=sys.stderr) or 1)
elif not m[2]:
    out = {"full_name": s["nwo"], "private": s["private"]}
elif m[2] == "pulls" and method == "POST":
    # Pull request 7, as the fixtures' runs on issue 3 expect.
    out = dict(body, number=max([6] + [p["number"] for p in s["pulls"]]) + 1, head=body["head"].split(":")[-1])
    s["pulls"].append(out)
elif m[2] == "pulls" and m[3]:
    out = next(dict(p, state="open") for p in s["pulls"] if p["number"] == int(m[3]))
    if method == "PATCH":
        out.update(body)
        next(p for p in s["pulls"] if p["number"] == int(m[3])).update(body)
elif m[2] == "pulls":
    out = [{"number": p["number"], "state": "open"} for p in s["pulls"] if "o:" + p["head"] == query.get("head")]
elif m[4] == "/timeline":
    out = []
elif m[4]:
    out = s["comments"].setdefault(m[3], [])
    if body is not None:
        n = sum(map(len, s["comments"].values())) + 1
        out.append({"id": n, "created_at": "2026-01-01T00:%02d:00Z" % n, "body": body["body"], "user": {"login": "me"}})
        out = out[-1]
elif m[3]:
    out = dict(s["issues"][m[3]], number=int(m[3]))
else:
    out = [dict(i, number=int(k)) for k, i in s["issues"].items()]
json.dump(s, open(state_path, "w"))
print(json.dumps(out))
