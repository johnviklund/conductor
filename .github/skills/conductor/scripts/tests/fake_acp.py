#!/usr/bin/env python3
"""Stands in for claude-agent-acp, codex-acp, copilot --acp and agy acp: an ACP server on stdio that runs fake_cli.py's jflow step
for each session/prompt, with a tool call around it.

fake_cli.py execs it as fake_acp.py NAME ARGS. Every message it receives, its argv and env, its pid and the step's pid
go to acp.jsonl beside FAKE_LOG. Scenario keys, beside fake_cli.py's: fail_resume (session/load fails), reject (models
session/set_config_option refuses; a model given at launch reaches fake_cli.py, which refuses it), permission (steps
whose turn asks session/request_permission first), drop_prompt (session/new replies, then the adapter exits without reading the prompt written to its open stdin),
close_before_prompt (session/new closes the adapter's stdin, replies and exits), hold_new (session/new waits for a file named release-new beside FAKE_LOG), untitled_permission (steps whose
permission request comes before
any tool notification and has no title), acp_hold (steps that wait for a file named release beside FAKE_LOG
after the tool call starts), no_options (session/new offers no config options), new_reject (models session/new
refuses when given at launch), effort_start and effort_reset (the effort a new session reports, and the one a model
change resets it to), acp_usage (step -> the result.usage its session/prompt reply carries), noise (text the adapter
writes to stderr at start and adds to each error it sends). codex-acp reports mode INITIAL_AGENT_MODE only when its CODEX_PATH script passes the conductor
profile to codex, as the real one does, and agent otherwise or under ignore_profile.
"""
import json
import os
import subprocess
import sys
import threading
import queue
import uuid
from pathlib import Path

name, args = sys.argv[1], sys.argv[2:]
scenario = json.loads(Path(os.environ["FAKE_SCENARIO"]).read_text())
logs = Path(os.environ["FAKE_LOG"]).parent
cli = {"claude-agent-acp": "claude", "codex-acp": "codex", "copilot": "copilot", "agy": "agy"}[name]
lock, replies, state = threading.Lock(), queue.Queue(), {"child": None, "cancelled": False}


def record(**fields):
    with lock, open(logs / "acp.jsonl", "a") as f:
        f.write(json.dumps({"bin": name, "pid": os.getpid(), **fields}) + "\n")


def send(message):
    if "error" in message:
        message = dict(message, error=dict(message["error"], message=message["error"]["message"] + noise))
    with lock:
        sys.stdout.write(json.dumps(dict(message, jsonrpc="2.0")) + "\n")
        sys.stdout.flush()


def update(sid, **fields):
    send({"method": "session/update", "params": {"sessionId": sid, "update": fields}})


wrapper = Path(os.environ.get("CODEX_PATH") or "/nonexistent") if cli == "codex" else Path("/nonexistent")
wrapper = wrapper.read_text() if wrapper.is_file() else ""
record(argv=args, env={k: os.environ.get(k) for k in ("CODEX_CONFIG", "INITIAL_AGENT_MODE", "TMPDIR", "JFLOW_GH_LOCAL",
                                                      "CODEX_PATH", "COPILOT_HOME")}, wrapper=wrapper)
if scenario.get("record_env"):
    with lock, open(logs / "recorded_env.jsonl", "a") as f:
        f.write(json.dumps({"bin": name, "argv": args,
                            "env": {k: os.environ[k] for k in scenario["record_env"] if k in os.environ}}) + "\n")
noise = f" {scenario['noise']}" if scenario.get("noise") else ""
if noise:
    print(noise.strip(), file=sys.stderr, flush=True)
config = json.loads(os.environ.get("CODEX_CONFIG") or "{}") if cli == "codex" else {}
session = {"model": config.get("model"), "effort": config.get("model_reasoning_effort") or scenario.get("effort_start")}


def options():
    if scenario.get("no_options"):
        return []
    profile = "permissions.conductor=" in wrapper and not scenario.get("ignore_profile")
    mode = [{"id": "mode", "category": "mode", "type": "select",
             "currentValue": os.environ["INITIAL_AGENT_MODE"] if profile else "agent"}] if cli == "codex" else []
    effort = ([] if session["model"] in scenario.get("no_effort", []) else
              [{"id": "effort", "category": "thought_level", "type": "select",
                "currentValue": session["effort"] or "default"}])
    return mode + [{"id": "model", "category": "model", "type": "select", "currentValue": session["model"] or "default"}] + effort


def step_name(prompt):
    return next((s for p, s in (("Conductor attribution probe", "probe"),
                                ("jflow build", "build"), ("jflow check", "check"), ("Fix ", "fix"), ("Finish finding", "fix"),
                                ("jflow done", "done")) if prompt.startswith(p)), "answer")


def prompt_turn(rid, sid, prompt, loaded):
    step = step_name(prompt)
    tool, bare = f"t-{uuid.uuid4().hex[:6]}", step in scenario.get("untitled_permission", [])
    record(tool=tool)
    if not bare:
        update(sid, sessionUpdate="tool_call", toolCallId=tool, title=f"jflow {step}", kind="execute", status="pending")
        update(sid, sessionUpdate="tool_call_update", toolCallId=tool, status="in_progress")
    if step in scenario.get("permission", []) + scenario.get("untitled_permission", []):
        send({"id": "perm-1", "method": "session/request_permission", "params": {
            "sessionId": sid, "toolCall": {"toolCallId": tool, **({} if bare else {"title": f"jflow {step}"})},
            "options": [{"optionId": "no", "name": "Reject", "kind": "reject_once"},
                        {"optionId": "yes", "name": "Allow", "kind": "allow_once"}]}})
        record(permission_reply=replies.get(timeout=30))
    if step in scenario.get("acp_hold", []):
        while not (logs / "release").exists() and not state["cancelled"]:
            threading.Event().wait(0.05)
    model, effort = session["model"], session["effort"]
    copilot_effort = ["--reasoning-effort", effort] if effort and model not in scenario.get("no_effort", []) else []
    headless = {"claude": ["-p", prompt, "--model", model, "--effort", effort, "--resume" if loaded else "--session-id", sid],
                "codex": ["exec", *(["resume"] if loaded else []), "-m", model, "-c",
                          f'model_reasoning_effort="{effort}"', *([sid] if loaded else []), prompt],
                "copilot": ["-p", prompt, "--model", model, *copilot_effort, "--resume" if loaded else "--session-id", sid],
                "agy": ["-p", prompt, "--model", model, "--effort", effort,
                        *(["--conversation", sid] if loaded else [])]}[cli]
    out = ""
    if not state["cancelled"]:
        child = state["child"] = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name("fake_cli.py")), *headless], stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, env=dict(os.environ, FAKE_AS=cli, FAKE_ACP="1"))
        record(child=child.pid, step=step)
        out = child.communicate()[0]
    if state["cancelled"]:
        update(sid, sessionUpdate="tool_call_update", toolCallId=tool, status="failed")
        send({"id": rid, "result": {"stopReason": "cancelled"}})
        return
    update(sid, sessionUpdate="tool_call_update", toolCallId=tool, status="completed" if child.returncode == 0 else "failed")
    update(sid, sessionUpdate="agent_message_chunk", content={"type": "text", "text": out})
    if child.returncode:
        send({"id": rid, "error": {"code": -32603, "message": out.strip() or f"exit {child.returncode}"}})
    else:
        used = scenario.get("acp_usage", {}).get(step)
        send({"id": rid, "result": {"stopReason": "end_turn", **({"usage": used} if used else {})}})


for raw in sys.stdin:
    message = json.loads(raw)
    method, params, rid = message.get("method"), message.get("params") or {}, message.get("id")
    if method is None:  # a reply to our permission request
        replies.put(message.get("result"))
        continue
    record(method=method, params={k: v for k, v in params.items() if k != "prompt"},
           prompt=params.get("prompt", [{}])[0].get("text") if method == "session/prompt" else None)
    if method == "initialize":
        send({"id": rid, "result": {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}}})
    elif method == "session/new":
        while scenario.get("hold_new") and not (logs / "release-new").exists():
            record(waiting_new=True)
            threading.Event().wait(0.05)
        options_ = (params.get("_meta") or {}).get("claudeCode", {}).get("options", {})
        session.update({k: options_[k] for k in ("model", "effort") if k in options_})
        if session["model"] in scenario.get("new_reject", []):
            send({"id": rid, "error": {"code": -32602, "message": "Invalid model: unavailable"}})
            continue
        if scenario.get("drop_prompt"):  # the adapter takes the prompt into its pipe, then exits unread
            record(dropped_prompt=True)
            send({"id": rid, "result": {"sessionId": str(uuid.uuid4()), "configOptions": []}})
            threading.Event().wait(1)
            os._exit(3)
        if scenario.get("close_before_prompt"):  # the adapter loses its input before any prompt can reach it
            os.close(0)
            record(closed_before_prompt=True)
            send({"id": rid, "result": {"sessionId": str(uuid.uuid4()), "configOptions": []}})
            threading.Event().wait(1)
            sys.exit(3)
        send({"id": rid, "result": {"sessionId": str(uuid.uuid4()), "configOptions": options()}})
    elif method == "session/load":
        if scenario.get("fail_resume"):
            send({"id": rid, "error": {"code": -32002, "message": f"Resource not found: session {params['sessionId']}"}})
        else:
            options_ = (params.get("_meta") or {}).get("claudeCode", {}).get("options", {})
            session.update({k: options_[k] for k in ("model", "effort") if k in options_})
            session["loaded"] = True
            send({"id": rid, "result": {"configOptions": options()}})
    elif method == "session/set_config_option":
        if params["configId"] == "model" and params["value"] in scenario.get("reject", []):
            send({"id": rid, "error": {"code": -32602, "message": f"model {params['value']} is not available"}})
        elif params["configId"] == "effort" and params["value"] in scenario.get("reject_effort", []):
            send({"id": rid, "error": {"code": -32602, "message": f"effort {params['value']} is not available"}})
        else:
            session["model" if params["configId"] == "model" else "effort"] = params["value"]
            if params["configId"] == "model" and scenario.get("effort_reset"):
                session["effort"] = scenario["effort_reset"]
            send({"id": rid, "result": {"configOptions": options()}})
    elif method == "session/prompt":
        threading.Thread(target=prompt_turn, args=(rid, params["sessionId"], params["prompt"][0]["text"],
                                                   session.get("loaded", False)), daemon=True).start()
    elif method == "session/cancel":
        state["cancelled"] = True
        if state["child"]:
            state["child"].kill()
    elif rid is not None:
        send({"id": rid, "error": {"code": -32601, "message": "Method not found"}})
