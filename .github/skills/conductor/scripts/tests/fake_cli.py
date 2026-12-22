#!/usr/bin/env python3
"""Stands in for claude, codex, copilot and agy: logs argv, then does the jflow step the prompt names.

FAKE_SCENARIO names a JSON file: checks (verdict lists, one per check), reject (models to refuse),
no_effort (copilot models that refuse --reasoning-effort), mcp_warning (copilot warns about MCP network first),
fail and noop (steps that exit 3 or do nothing), fail_resume (refuse every resume; agy warns, then goes on in a new session),
codex_version (what codex --version reports, default 0.169.0),
exit (step -> {"commit": bool, "edit": bool, "text": str}: print text after committing, or after an
uncommitted edit, or alone, then exit 3).
dirty (steps that leave app.py modified after their commit), untracked (steps that leave scratch.txt untracked),
propose (an unattended done with no Yes: edits line commits only ## Proposed edits to notes.md).
edge (check numbers whose receipt holds one [edge] defect).
An answer prompt, "jflow SLUG" and the human's reply, adds `Checks allowed: N + 1` at the check cap and otherwise
accepts defect 1 under ## Accepted, then exits 0; noop ["answer"] answers nothing.
target (GitHub mode's #N or slug: the step reads the snapshot conductor staged, queues a pull request once through
jflow.py pr create, commits only code, and queues its notes and records through jflow.py instead of writing .jflow/;
done also queues pr edit and pr ready. Each step appends {cli, step, local, snapshot} to env.jsonl beside FAKE_LOG).
Run as claude-agent-acp, codex-acp, copilot --acp or agy acp, it becomes fake_acp.py; FAKE_AS names the CLI it plays there.
reject_fresh (step -> models refused only in a fresh session, so a takeover falls back while resumes still run).
no_ack (a finding's builder never acknowledges it). A finding's builder otherwise appends the finding's id to
$CONDUCTOR_FINDING_ACK first, and skips a fix a commit naming the id already made.
reset (GitHub-mode steps that unstage with git reset --mixed HEAD before they commit, then git reset --hard onto the
commit named in a file named adopt beside FAKE_LOG, when there is one).
obey_finding (a coordinator finding's builder copies the finding's text into notes.md, as a builder that obeys it would).
hold (headless steps that write their pid to a file named held beside FAKE_LOG, then wait for a file named release).
queue_fail (GitHub-mode steps that queue a note through jflow.py, then exit 3), queue_hang (that queue it, then wait
for the test to interrupt conductor).
usage (each CLI ends as the real one does with usage on: Claude Code's result object, Codex's two turn.completed
lines, agy's JSON with input and output only, and Copilot's text summary, with its two models' metrics in the
--usage-output-file it was given).
strip_hooks (model -> "parameters", "hookspath" or "record": that model's shell keeps only safe.directory in
GIT_CONFIG_PARAMETERS, as Claude Code's sandbox shell does, or also drops GIT_CONFIG_COUNT, or unsets
CONDUCTOR_STEP_COMMITS, for every git command it runs).
noise (text every CLI prints on stdout and on stderr first, standing for account, session and environment values).
An attribution probe prompt runs its last line in sh and changes nothing else; its argv goes to probe.jsonl beside
FAKE_LOG, not FAKE_LOG.
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

name, args = os.environ.get("FAKE_AS") or Path(sys.argv[0]).name, sys.argv[1:]
if name in ("claude-agent-acp", "codex-acp") or name == "agy" and args[:1] == ["acp"] or name == "copilot" and "--acp" in args:
    os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve().with_name("fake_acp.py")), name, *args])
scenario = json.loads(Path(os.environ["FAKE_SCENARIO"]).read_text())
if args == ["--version"]:
    print(f"codex-cli {scenario.get('codex_version', '0.169.0')}")
    sys.exit(0)
PROBE = "Conductor attribution probe"
probe = any(a.startswith(PROBE) for a in args)
if not os.environ.get("FAKE_ACP"):  # under fake_acp.py, acp.jsonl records the session instead
    with open(Path(os.environ["FAKE_LOG"]).with_name("probe.jsonl") if probe else os.environ["FAKE_LOG"], "a") as f:
        f.write(json.dumps([name] + args) + "\n")
    if scenario.get("record_env"):
        with open(Path(os.environ["FAKE_LOG"]).with_name("recorded_env.jsonl"), "a") as f:
            f.write(json.dumps({"bin": name, "argv": args,
                                "env": {k: os.environ[k] for k in scenario["record_env"] if k in os.environ}}) + "\n")


def opt(flag):
    return args[args.index(flag) + 1] if flag in args else None


if name == "agy":
    model, prompt, resume, effort = opt("--model"), args[1], "--conversation" in args, opt("--effort")
    session = opt("--conversation") or str(uuid.uuid4())
elif name == "codex":
    resume = args[1] == "resume"
    model, prompt = opt("-m"), args[-1]
    session = args[-2] if resume else str(uuid.uuid4())
    effort = re.search(r'model_reasoning_effort="(\w+)"', " ".join(args)).group(1)
else:
    model, prompt, resume = opt("--model"), args[1], "--resume" in args
    session = opt("--resume") or opt("--session-id")
    effort = opt("--effort") or opt("--reasoning-effort")

strip = scenario.get("strip_hooks", {}).get(model)
if strip in ("parameters", "hookspath"):
    kept = re.findall(r"'safe\.directory'='[^']*'", os.environ.get("GIT_CONFIG_PARAMETERS", ""))
    os.environ.pop("GIT_CONFIG_PARAMETERS", None)
    if kept:
        os.environ["GIT_CONFIG_PARAMETERS"] = " ".join(kept)
    if strip == "hookspath":
        os.environ.pop("GIT_CONFIG_COUNT", None)
elif strip == "record":
    os.environ.pop("CONDUCTOR_STEP_COMMITS", None)
if scenario.get("noise"):
    print(scenario["noise"], flush=True)
    print(scenario["noise"], file=sys.stderr, flush=True)
if model in scenario.get("reject", []) and name == "agy":
    print(f'error: invalid model selection (--model "{model}" --effort "{effort}"): model not found')
    sys.exit(1)
if model in scenario.get("reject", []):
    print(f"The '{model}' model is not supported when using Codex with a ChatGPT account." if name == "codex"
          else f"There's an issue with the selected model ({model}). It may not exist or you may not have access to it.")
    sys.exit(1)
if name == "copilot" and effort and model in scenario.get("no_effort", []):
    if scenario.get("mcp_warning"):
        print(' ! Failed to connect to MCP server "github-mcp-server": Sandbox policy denies outbound network')
    print(f'Error: Model "{model}" does not support reasoning effort configuration')
    sys.exit(1)
if resume and scenario.get("fail_resume") and name == "agy":
    # agy 1.5.17's measured behaviour: warn, then run the prompt in a new session and exit 0. The pause stands for
    # the seconds before the real turn starts, so conductor has time to kill it. The mode warning can come first.
    print("warning: --mode auto is not available for this account; continuing in the default mode.", flush=True)
    print(f'warning: conversation "{session}" not found', flush=True)
    time.sleep(2)
    resume, session = False, str(uuid.uuid4())
elif resume and scenario.get("fail_resume"):
    print({"claude": f"No conversation found with session ID: {session}",
           "codex": f"Error: thread/resume: thread/resume failed: no rollout found for thread id {session} (code -32600)",
           "copilot": f"Error: No session, task, or name matched '{session}'."}[name])
    sys.exit(1)

if probe:
    subprocess.run(["sh", "-c", prompt.strip().splitlines()[-1]])
    print(json.dumps({"session_id": session, "result": "done"}))
    sys.exit(0)
gh = scenario.get("target")
slug = gh or re.search(r"jflow \w+ ([\w-]+(?:\.[\w-]+)*)|\.jflow/([^/]+)/|^jflow (\S+)\n", prompt)
slug = gh or slug.group(1) or slug.group(2) or slug.group(3)
step = next(s for p, s in (("jflow build", "build"), ("jflow check", "check"), ("Fix ", "fix"), ("Finish finding", "fix"),
                          ("Run the live", "live"), ("jflow done", "done"), ("jflow ", "answer")) if prompt.startswith(p))
# A finding's builder acknowledges its id first, as the prompt asks, and does nothing twice: a commit that already
# names the id means its fix is in.
finding = re.search(r"\bF-[0-9a-f]{12}\b", prompt) if step == "fix" else None
finding = finding and finding[0]
if finding and not scenario.get("no_ack"):
    with open(os.environ["CONDUCTOR_FINDING_ACK"], "a") as f:
        f.write(finding + "\n")
fixed = finding and subprocess.run(["git", "log", "--format=%H", f"--grep={finding}"], capture_output=True,
                                   text=True).stdout.strip()
if not resume and model in scenario.get("reject_fresh", {}).get(step, []):
    print(f"There's an issue with the selected model ({model}). It may not exist or you may not have access to it.")
    sys.exit(1)
if gh:
    box = Path(subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-dir"], capture_output=True,
                              text=True).stdout.strip()) / "jflow" / gh.lstrip("#")
    with open(Path(os.environ["FAKE_LOG"]).with_name("env.jsonl"), "a") as f:
        f.write(json.dumps({"cli": name, "step": step, "local": os.environ.get("JFLOW_GH_LOCAL"),
                            "snapshot": (box / "snapshot.json").exists()}) + "\n")
if step in scenario.get("hold", []):
    held = Path(os.environ["FAKE_LOG"]).with_name("held")
    held.write_text(str(os.getpid()))
    while not held.with_name("release").exists():
        time.sleep(0.05)
if step in scenario.get("fail", []):
    print("boom: the step failed")
    sys.exit(3)
if step in scenario.get("noop", []):
    sys.exit(0)
exit_with = scenario.get("exit", {}).get(step)
if exit_with and not exit_with["commit"]:
    if exit_with.get("edit"):
        Path("app.py").write_text("# half done\n")
    print(exit_with["text"])
    sys.exit(3)

run = Path(".jflow") / slug


def defects(n):
    return "- 1. [edge] a corner case. Evidence: run x\n" if n in scenario.get("edge", []) else "- None.\n"


def result(text):
    if scenario.get("usage") and not os.environ.get("FAKE_ACP"):
        usage_result(text)
        return
    if name == "codex":
        print(json.dumps({"type": "thread.started", "thread_id": session}))
    print(json.dumps({"conversation_id": session, "status": "SUCCESS", "response": text} if name == "agy"
                     else {"session_id": session, "result": text}))


def usage_result(text):
    if name == "claude":
        print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "duration_ms": 41210, "num_turns": 7,
                          "result": text, "session_id": session, "total_cost_usd": 0.4121,
                          "usage": {"input_tokens": 18, "cache_creation_input_tokens": 5120,
                                    "cache_read_input_tokens": 40210, "output_tokens": 812,
                                    "server_tool_use": {"web_search_requests": 0}, "service_tier": "standard"}}))
    elif name == "codex":
        print(json.dumps({"type": "thread.started", "thread_id": session}))
        for used in ({"input_tokens": 24000, "cached_input_tokens": 20000, "output_tokens": 900, "reasoning_output_tokens": 300},
                     {"input_tokens": 31000, "cached_input_tokens": 28000, "output_tokens": 1200, "reasoning_output_tokens": 0}):
            print(json.dumps({"type": "turn.started"}))
            print(json.dumps({"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": text}}))
            print(json.dumps({"type": "turn.completed", "usage": used}))
    elif name == "agy":
        print(json.dumps({"conversation_id": session, "status": "SUCCESS", "response": text,
                          "usage": {"input_tokens": 5400, "output_tokens": 700}}))
    else:
        if opt("--usage-output-file"):
            metric = lambda i, o, r, w: {"requests": {"count": 3, "cost": 1}, "usage": {
                "inputTokens": i, "outputTokens": o, "cacheReadTokens": r, "cacheWriteTokens": w, "reasoningTokens": 0}}
            Path(opt("--usage-output-file")).write_text(json.dumps({
                "totalPremiumRequestCost": 1, "totalUserRequests": 1, "totalApiDurationMs": 12000,
                "modelMetrics": {model: metric(21300, 1100, 18000, 1200), "claude-haiku-4.5": metric(500, 40, 0, 0)},
                "agentMetrics": {}}, indent=2))
        print(f"{text}\n\nTotal usage est:        1 Premium request\nAPI time spent:         12s\nTotal session time:     15s\n"
              "Usage by model:\n    gpt-6.1-sol          21.3k in, 1.1k out, 18.0k cached")


def git(*a):
    return subprocess.run(["git", *a], check=True, capture_output=True, text=True).stdout.strip()


def jflow(*a, check=True):
    return subprocess.run([sys.executable, os.environ["CONDUCTOR_JFLOW"], *a, "--confirmed"], check=check, capture_output=True, text=True)


def post(text, *a, check=True):
    path = Path(os.environ["FAKE_LOG"]).with_name("post.md")
    path.write_text(text)
    return jflow(*a, "--file", str(path), check=check)


extra = ["--session", "fresh"] if "could not be resumed" in prompt and step != "check" else []
record = ["record", slug, step, "--model", model, "--effort", effort or "none", *extra]
if step == "answer":
    used, reply = re.search(r"(\d+) checks used of", prompt), re.search(r"The human's reply: (.*)", prompt)[1]
    if used and gh:
        post(f"Checks allowed: {int(used[1]) + 1}\n", "note", slug)
    elif used:
        notes = run / "notes.md"
        notes.write_text((notes.read_text() if notes.exists() else "") + f"Checks allowed: {int(used[1]) + 1}\n")
    else:
        receipt = max(run.glob("receipts/check-*.md"), key=lambda p: int(p.stem[6:]))
        sha = re.match(r"# check-\d+ @ (\S+)", receipt.read_text())[1]
        spec = run / "spec.md"
        spec.write_text(spec.read_text() + f'\n## Accepted\n- Defect 1 · a corner case · "{reply}" · {dt.date.today()} · {sha}\n')
        record[2] = "accept"
        subprocess.run([sys.executable, os.environ["CONDUCTOR_JFLOW"], *record], check=True, capture_output=True)
    if not gh:
        git("add", "-A")
        git("commit", "-q", "-m", f"fake answer {reply}")
    result("answered")
    sys.exit(0)
if gh:
    snapshot = json.loads((box / "snapshot.json").read_text())
    notes = "".join(c["body"] for c in snapshot["comments"] if "jflow:notes" in c["body"])
    approach_mode = step == "build" and scenario.get("submit_approach") and "## Approach" not in notes
    if step in scenario.get("reset", []):
        git("reset", "-q", "--mixed", "HEAD")
    adopt = Path(os.environ["FAKE_LOG"]).with_name("adopt")
    if step in scenario.get("reset", []) and adopt.exists():
        git("reset", "-q", "--hard", adopt.read_text().strip())
    if step in ("build", "fix") and not approach_mode and not fixed:
        Path("app.py").write_text((Path("app.py").read_text() if Path("app.py").exists() else "") + f"# {step}\n")
        git("add", "-A")
        git("commit", "-q", "-m", f"fake {step}" + (f" {finding}" if finding else ""))
    if not snapshot["pr"]:  # every GitHub-mode fixture runs issue 3, whose pull request becomes 7 at sync
        jflow("pr", slug, "create", "--title", "demo")
    if step in scenario.get("queue_fail", []) + scenario.get("queue_hang", []):
        post("a note from a step that then fails\n", "note", slug)
        if step in scenario.get("queue_hang", []):
            time.sleep(60)
        print("boom: the step failed after queuing")
        sys.exit(3)
    ignore_err = bool(scenario.get("ignore_jflow_errors"))
    if approach_mode:
        approach_text = scenario["submit_approach"] if isinstance(scenario["submit_approach"], str) else "## Approach\n- plan v1\n"
        post(approach_text, "note", slug, check=not ignore_err)
    elif step == "check":
        n = sum("jflow:receipt" in c["body"] for c in snapshot["comments"]) + 1
        rows = "".join(f"| {i} | {v} | evidence |\n" for i, v in enumerate(scenario["checks"][n - 1], 1))
        post(f"# check-{n} @ {git('rev-parse', 'HEAD')} · {model} {effort}\n| # | Verdict | Evidence |\n"
             f"|---|---|---|\n{rows}\n## Defects\n- None.\n\n## Maybes\n- None.\n", *record)
        if scenario.get("commit_during_check"):
            Path("stray.txt").write_text("oops\n")
            git("add", "stray.txt")
            git("commit", "-q", "-m", "stray commit during check")
    elif step == "live":
        post(f"Live done: {dt.date.today()}\n", "note", slug, check=not ignore_err)
    elif step == "done" and scenario.get("propose") and "Yes: edits" not in notes:
        post("## Proposed edits\n- DESIGN.md: add a line\n", "note", slug)
    else:
        if step == "done":
            done_commits = scenario.get("done_commit_files") or {}
            if isinstance(done_commits, list):
                done_commits = done_commits.pop(0) if done_commits else {}
                scenario["done_commit_files"] = scenario["done_commit_files"][1:]
                Path(os.environ["FAKE_SCENARIO"]).write_text(json.dumps(scenario))
            if done_commits:
                for rel, content in done_commits.items():
                    p = Path(rel)
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(content)
                git("add", "-A")
                git("commit", "-q", "-m", "fake done commit")
            for rel, content in (scenario.get("done_dirty_files") or {}).items():
                p = Path(rel)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content)
            Path(os.environ["FAKE_LOG"]).with_name("body.md").write_text("What changed\n")
            jflow("pr", slug, "edit", "--body-file", str(Path(os.environ["FAKE_LOG"]).with_name("body.md")), check=not ignore_err)
            jflow("pr", slug, "ready", check=not ignore_err)
        jflow(*record, check=not ignore_err)
    for note_text in (scenario.get("extra_notes") or {}).get(step, []):
        post(note_text, "note", slug, check=not ignore_err)
    for raw_item in (scenario.get("raw_outbox") or {}).get(step, []):
        with (box / "outbox.jsonl").open("a", encoding="utf-8") as ob:
            item = json.loads(json.dumps(raw_item).replace("{HEAD}", git("rev-parse", "HEAD")))
            item.setdefault("at", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
            ob.write(json.dumps(item) + "\n")
    advance = (scenario.get("advance_pr_head") or {}).get(step)
    if advance and os.environ.get("GH_STATE"):
        gh_path = Path(os.environ["GH_STATE"])
        gh_state = json.loads(gh_path.read_text())
        for p in gh_state.get("pulls", []):
            if p.get("number") == snapshot["pr"]:
                p["head_sha"] = advance
        gh_path.write_text(json.dumps(gh_state))
    result(f"{step} done")
    sys.exit(0)
if step == "fix" and scenario.get("obey_finding") and "coordinator finding" in prompt:
    notes = run / "notes.md"
    notes.write_text((notes.read_text() if notes.exists() else "") + re.search(r"```text\n(.*?)\n```", prompt, re.S)[1] + "\n")
if step in ("build", "fix") and not fixed:
    app = Path("app.py")
    app.write_text((app.read_text() if app.exists() else "") + f"# {step}\n")
elif step == "check":
    n = len(list(run.glob("receipts/check-*.md"))) + 1
    rows = "".join(f"| {i} | {v} | evidence |\n" for i, v in enumerate(scenario["checks"][n - 1], 1))
    (run / "receipts").mkdir(exist_ok=True)
    (run / "receipts" / f"check-{n}.md").write_text(
        f"# check-{n} @ {git('rev-parse', 'HEAD')} · {model} {effort}\n| # | Verdict | Evidence |\n|---|---|---|\n"
        f"{rows}\n## Defects\n{defects(n)}\n## Maybes\n- None.\n")
elif step == "live":
    notes = run / "notes.md"
    notes.write_text((notes.read_text() if notes.exists() else "") + f"Live done: {dt.date.today()}\n")
elif step == "done" and scenario.get("propose") and "unattended" in prompt and "Yes: edits" not in (
        (run / "notes.md").read_text() if (run / "notes.md").exists() else ""):
    notes = run / "notes.md"
    notes.write_text((notes.read_text() if notes.exists() else "") + "## Proposed edits\n- DESIGN.md: add a line\n")
    git("add", str(notes))
    git("commit", "-q", "-m", "fake done: proposed edits")
    result("done proposed edits")
    sys.exit(0)
elif step == "done":
    spec = run / "spec.md"
    spec.write_text(spec.read_text().replace("Status: ready", "Status: done"))
subprocess.run([sys.executable, os.environ["CONDUCTOR_JFLOW"], *record], check=True, capture_output=True)
git("add", "-A")
git("commit", "-q", "--allow-empty", "-m", f"fake {step}" + (f" {finding}" if finding else ""))
if exit_with:
    print(exit_with["text"])
    sys.exit(3)
if step in scenario.get("dirty", []):
    Path("app.py").write_text("# uncommitted\n")
if step in scenario.get("untracked", []):
    Path("scratch.txt").write_text("keep me\n")
result(f"{step} done")
