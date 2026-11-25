#!/usr/bin/env python3
"""Stands in for gh api, the only gh command jflow.py runs: issues, comments and pull requests kept in GH_STATE.

GH_STATE is a JSON file: nwo, private, issues ({number: {title}}), pulls ([{number, head}]),
comments ({number: [comment]}). Every comment is by the gh user, "me".
"""
import json
import os
import re
import sys

state_path, args = os.environ["GH_STATE"], sys.argv[1:]
s = json.load(open(state_path))
path = args[1].split("?")[0].replace("{owner}/{repo}", s["nwo"])
query = dict(q.split("=", 1) for q in (args[1].split("?") + [""])[1].split("&") if q)
body = json.loads(sys.stdin.read()) if "--input" in args else None
m = re.fullmatch(r"repos/([^/]+/[^/]+)(?:/(issues|pulls)(?:/(\d+)(/comments|/timeline)?)?)?", path)
if path == "user":
    out = {"login": "me"}
elif not m or m[1] != s["nwo"]:
    sys.exit(print("gh: Not Found (HTTP 404)", file=sys.stderr) or 1)
elif not m[2]:
    out = {"full_name": s["nwo"], "private": s["private"]}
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
else:
    out = [dict(i, number=int(k)) for k, i in s["issues"].items()]
json.dump(s, open(state_path, "w"))
print(json.dumps(out))
