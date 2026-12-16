"""Host-side safety guards for conductor: trusted decision ledger, contribution ledger, findings queue,
full-queue validation, sync provenance, and candidate-tree proof verification.

Standard library only, Python 3.9+. Stored outside the repo and .git so sandboxed workers
cannot tamper with trusted approvals or sync provenance.
"""
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import uuid
from pathlib import Path

MARK_RE = re.compile(r"^<!-- jflow:(spec|accepted|notes|receipt|record) v1((?: [a-z]+=[\w.#-]+)*) -->\n?")
COMMENT_PATH_RE = re.compile(r"^repos/([^/\s]+/[^/\s]+)/issues/(\d+|\{pr\})/comments$")
JSON_BLOCK_RE = re.compile(r"```json\n(.*?)\n```", re.S)
YES_LINE_RE = re.compile(r"^[ \t]*Yes:[ \t]*([^\s·]+(?:[ \t]+check-\d+)?)", re.M | re.I)
CHECKS_ALLOWED_RE = re.compile(r"^[ \t]*Checks allowed:[ \t]*(\d+)", re.M | re.I)
LIVE_DONE_RE = re.compile(r"^[ \t]*Live done:", re.M | re.I)
ACCEPTED_LINE_RE = re.compile(r"^- (Row|Defect) (\d+) ·.*· ([0-9a-f]{7,40})\s*$", re.M)
WAIT_POINTS = ("approach", "gate", "done", "edits")


def trust_root():
    """Host-only state directory outside every repo and .git folder."""
    explicit = os.environ.get("CONDUCTOR_STATE_DIR", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "state")
    return (base / "conductor").resolve()


def run_trust_dir(common_git_dir, target_id, gh):
    """Per-(repo, run) trusted directory under trust_root()."""
    repo_hash = hashlib.sha256(str(Path(common_git_dir).resolve()).encode("utf-8")).hexdigest()[:16]
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(target_id))
    return trust_root() / repo_hash / (f"gh-{safe_id}" if gh else f"file-{safe_id}")


def atomic_write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read_json_file(path):
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def is_code_path(path):
    """jflow's rule: a path counts as code unless it is a .jflow/ run file; .jflow/config.json counts."""
    return bool(path) and (not path.startswith(".jflow/") or path == ".jflow/config.json")


@contextlib.contextmanager
def _locked(path, mode):
    """Hold a flock on path's sibling .lock file: a rewrite replaces path itself, so the lock cannot live on it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".lock"), "a", encoding="utf-8") as lock:
        fcntl.flock(lock, mode)
        yield


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _items(path):
    out = []
    for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def append_jsonl(path, record):
    """Append one record under the lock, so a coordinator and a running conductor never interleave."""
    with _locked(path, fcntl.LOCK_EX), path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(dict(record, at=_now()), sort_keys=True) + "\n")


def read_jsonl(path):
    if not path.is_file():
        return []
    with _locked(path, fcntl.LOCK_SH):
        return _items(path)


def _finding_states_and_digests(items):
    states, digests = {}, {}
    for item in items:
        iid = item.get("id")
        if not iid:
            continue
        states[iid] = item.get("event")
        if item.get("sha256"):
            digests[iid] = item["sha256"]
        elif isinstance(item.get("text"), str) and iid not in digests:
            digests[iid] = hashlib.sha256(item["text"].encode("utf-8")).hexdigest()
    return states, digests


def _scrub_items(items, states, digests):
    drop_ids = {iid for iid, st in states.items() if st in ("acknowledged", "done", "returned")}
    if not drop_ids:
        return False
    changed = False
    for item in items:
        iid = item.get("id")
        if iid not in drop_ids:
            continue
        if "sha256" not in item and iid in digests:
            item["sha256"] = digests[iid]
            changed = True
        if "text" in item:
            item.pop("text", None)
            changed = True
    return changed


def _rewrite_findings(findings_path, items):
    tmp = findings_path.with_name(f"{findings_path.name}.{os.getpid()}.tmp")
    tmp.write_text("".join(json.dumps(i, sort_keys=True) + "\n" for i in items), encoding="utf-8")
    os.replace(tmp, findings_path)


def scrub_acknowledged_findings(findings_path):
    """Drop raw text left on disk for acknowledged, done or returned findings (e.g. after upgrading from an older
    conductor), backfilling each finding's full SHA-256 digest before removing text."""
    if not findings_path.is_file():
        return
    with _locked(findings_path, fcntl.LOCK_EX):
        items = _items(findings_path)
        states, digests = _finding_states_and_digests(items)
        if _scrub_items(items, states, digests):
            _rewrite_findings(findings_path, items)


def update_finding(findings_path, fid, event, drop_text=False, **fields):
    """Add event to finding fid, dropping its text when asked, by an atomic rewrite under the lock: a crash leaves
    the old file or the new one, never half of either."""
    with _locked(findings_path, fcntl.LOCK_EX):
        items = _items(findings_path)
        for item in items:
            if drop_text and item.get("id") == fid:
                if "sha256" not in item and isinstance(item.get("text"), str):
                    item["sha256"] = hashlib.sha256(item["text"].encode("utf-8")).hexdigest()
                item.pop("text", None)
        items.append(dict(fields, event=event, id=fid, at=_now()))
        _rewrite_findings(findings_path, items)


def submit_finding(findings_path, text):
    """Queue text once under the findings lock, or match/refuse against an unfinished acknowledged finding.
    Returns (action, fid, info):
      - ('resubmit', fid, digest): exact SHA-256 match for an unfinished acknowledged finding (nothing written)
      - ('conflict', acked_id, expected_digest): non-matching text while acked_id waits (nothing written)
      - ('existing', fid, state): fid was already submitted, done or returned (nothing written)
      - ('queued', fid, digest): appended new submitted record with sha256 and text
    """
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    fid = f"F-{digest[:12]}"
    with _locked(findings_path, fcntl.LOCK_EX):
        items = _items(findings_path)
        states, digests = _finding_states_and_digests(items)
        if _scrub_items(items, states, digests):
            _rewrite_findings(findings_path, items)
        acked = next((iid for iid, st in states.items() if st == "acknowledged"), None)
        if acked is not None:
            expected = digests.get(acked)
            if fid == acked and expected and expected == digest:
                return "resubmit", acked, digest
            return "conflict", acked, expected
        state = states.get(fid)
        if state:
            return "existing", fid, state
        with findings_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"event": "submitted", "id": fid, "sha256": digest, "text": text, "at": _now()},
                               sort_keys=True) + "\n")
        return "queued", fid, digest


def finding_state(findings_path, fid):
    """submitted, acknowledged, done or returned for a known finding id; None for an unknown one."""
    state = None
    for item in read_jsonl(findings_path):
        if item.get("id") == fid:
            state = item.get("event")
    return state


def pending_findings(findings_path):
    """Findings not yet done or returned, oldest first, with their sha256 digest and whether the builder acknowledged
    each. Acknowledged findings keep only their digest on disk and omit text here."""
    items = read_jsonl(findings_path)
    state, digests = _finding_states_and_digests(items)
    out, seen = [], set()
    for item in items:
        iid = item.get("id")
        if not iid or iid in seen or state.get(iid) not in ("submitted", "acknowledged"):
            continue
        seen.add(iid)
        acked = state[iid] == "acknowledged"
        entry = dict(item, acknowledged=acked)
        if iid in digests:
            entry["sha256"] = digests[iid]
        if acked:
            entry.pop("text", None)
        out.append(entry)
    return out


def append_decision(decisions_path, *, repo_id, nwo, target_id, spec_sha256, question_sha256,
                    action, decision, words, actor, source, extra=None):
    """Record a bound decision in the host-side trusted ledger."""
    decisions_path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "v": 1,
        "id": str(uuid.uuid4()),
        "repo_id": str(repo_id),
        "nwo": nwo or None,
        "target_id": str(target_id),
        "spec_sha256": spec_sha256 or "",
        "question_sha256": question_sha256,
        "action": action,
        "decision": decision,
        "words": words,
        "actor": actor,
        "source": source,
        "decided_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    if extra:
        record.update(extra)
    with decisions_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, sort_keys=True) + "\n")
    return record


def load_decisions(decisions_path):
    if not decisions_path.is_file():
        return []
    out = []
    try:
        for line in decisions_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            if isinstance(item, dict) and item.get("v") == 1:
                out.append(item)
    except (OSError, ValueError):
        return []
    return out


def has_trusted_approval(decisions_path, *, repo_id, nwo, target_id, spec_sha256, action,
                         question_sha256=None, require_human=False):
    nwo_l = (nwo or "").lower()
    for d in reversed(load_decisions(decisions_path)):
        if d.get("decision") != "approve" or d.get("action") != action:
            continue
        if d.get("repo_id") != str(repo_id) or str(d.get("target_id", "")) != str(target_id):
            continue
        if nwo_l and (d.get("nwo") or "").lower() != nwo_l:
            continue
        if not nwo_l and d.get("nwo"):
            continue
        if d.get("spec_sha256") != (spec_sha256 or ""):
            continue
        if question_sha256 is not None and d.get("question_sha256") != question_sha256:
            continue
        if require_human and d.get("source") != "human":
            continue
        return True
    return False


def note_directives(text):
    norm = (text or "").replace("\r\n", "\n")
    found = []
    for m in YES_LINE_RE.finditer(norm):
        pt = " ".join(m.group(1).strip().lower().split())
        found.append(("yes", pt))
    for m in CHECKS_ALLOWED_RE.finditer(norm):
        found.append(("checks_allowed", int(m.group(1))))
    if LIVE_DONE_RE.search(norm):
        found.append(("live_done", True))
    return found


def validate_outbox_queue(raw_lines, *, step, nwo, issue, pr_num, expected_head=None,
                          answer_ctx=None, live_authorized=False, ask_first_unapproved=False, retry=False):
    """Validate EVERY item in outbox.jsonl before sending any item.

    Returns (ok, error_message, effects_dict). On any forbidden, malformed, or out-of-scope item,
    returns (False, reason, {}) so the caller sends zero writes.
    """
    items = []
    for idx, raw in enumerate(raw_lines, 1):
        try:
            item = json.loads(raw)
        except ValueError:
            return False, f"outbox line {idx}: invalid JSON", {}
        if not isinstance(item, dict):
            return False, f"outbox line {idx}: expected JSON object", {}
        items.append((idx, item))

    pr_created = False
    effects = {"checks_allowed": None, "accepted_items": [], "supply_check": None, "has_ready": False,
               "has_done_record": False, "pr_create_sha": None}

    allowed_pr_ops = {
        "build": {"create"},
        "check": set(),
        "fix": set(),
        "live": set(),
        "answer": set(),
        "done": {"push", "edit", "ready"},
    }
    if step not in allowed_pr_ops:
        return False, f"unknown step {step!r} for queue validation", {}

    nwo_l = (nwo or "").lower()
    issue_s = str(issue)
    pr_s = str(pr_num) if pr_num is not None else None
    bkind = (answer_ctx or {}).get("blocker_kind")
    ans_check_n = (answer_ctx or {}).get("check_n")

    for idx, item in items:
        op = item.get("op")
        if op not in ("api", "pr"):
            return False, f"outbox item {idx}: unsupported op {op!r}", {}

        # Optional provenance fields on queued items must match target repo/issue if present.
        if item.get("nwo") and str(item["nwo"]).lower() != nwo_l:
            return False, f"outbox item {idx}: repo {item['nwo']!r} does not match {nwo!r}", {}
        if item.get("issue") is not None and str(item["issue"]) != issue_s:
            return False, f"outbox item {idx}: issue #{item['issue']} does not match #{issue_s}", {}

        if op == "pr":
            do = item.get("do")
            if do not in allowed_pr_ops[step]:
                return False, f"outbox item {idx}: step {step!r} cannot queue pr {do!r}", {}
            if do == "create":
                if (pr_num is not None and not retry) or pr_created:
                    return False, f"outbox item {idx}: duplicate pr create when pull request already exists or is queued", {}
                if not isinstance(item.get("title"), str) or not item["title"].strip():
                    return False, f"outbox item {idx}: pr create missing title", {}
                pr_created = True
                if isinstance(item.get("sha"), str):
                    effects["pr_create_sha"] = item["sha"]
            elif do == "edit":
                if pr_num is None and not pr_created:
                    return False, f"outbox item {idx}: pr edit without an existing pull request", {}
                if not isinstance(item.get("body"), str):
                    return False, f"outbox item {idx}: pr edit missing body", {}
            elif do == "ready":
                if pr_num is None and not pr_created:
                    return False, f"outbox item {idx}: pr ready without an existing pull request", {}
                effects["has_ready"] = True
            continue

        # op == "api"
        method = item.get("method")
        if method not in (None, "POST"):
            return False, f"outbox item {idx}: forbidden HTTP method {method!r}", {}
        path = item.get("path")
        if not isinstance(path, str):
            return False, f"outbox item {idx}: api path must be a string", {}
        m = COMMENT_PATH_RE.fullmatch(path)
        if not m:
            return False, f"outbox item {idx}: forbidden API endpoint {path!r}", {}
        path_nwo, target_num = m.group(1), m.group(2)
        if path_nwo.lower() != nwo_l:
            return False, f"outbox item {idx}: target repo {path_nwo!r} does not match {nwo!r}", {}
        valid_targets = {issue_s}
        if pr_s is not None:
            valid_targets.add(pr_s)
            if retry:
                valid_targets.add("{pr}")
        elif pr_created:
            valid_targets.add("{pr}")
        if target_num not in valid_targets:
            return False, f"outbox item {idx}: target #{target_num} is outside issue #{issue_s} / PR #{pr_s or '<none>'}", {}

        body_obj = item.get("body")
        if not isinstance(body_obj, dict) or not isinstance(body_obj.get("body"), str):
            return False, f"outbox item {idx}: comment body missing", {}
        raw_body = body_obj["body"].replace("\r\n", "\n")
        mark = MARK_RE.match(raw_body)
        if not mark:
            return False, f"outbox item {idx}: comment lacks a valid jflow marker", {}
        kind = mark.group(1)
        attrs = dict(x.split("=", 1) for x in mark.group(2).split())
        content = raw_body[mark.end():]
        is_pr_target = target_num != issue_s or (pr_s == issue_s)

        if kind == "spec":
            return False, f"outbox item {idx}: workers cannot modify or post jflow:spec", {}

        if kind == "accepted":
            if step != "answer" or bkind not in ("edge", "carried", "stuck", "cap"):
                return False, f"outbox item {idx}: step {step!r} cannot accept defects or rows", {}
            if target_num != issue_s:
                return False, f"outbox item {idx}: jflow:accepted must target issue #{issue_s}", {}
            for am in ACCEPTED_LINE_RE.finditer(content):
                effects["accepted_items"].append(f"{am.group(1)} {am.group(2)}")
            continue

        if kind == "receipt":
            if step != "check":
                return False, f"outbox item {idx}: step {step!r} cannot post a check receipt", {}
            if not is_pr_target:
                return False, f"outbox item {idx}: check receipt must target the pull request", {}
            if expected_head and attrs.get("sha") and attrs["sha"] != expected_head:
                return False, f"outbox item {idx}: receipt sha {attrs['sha'][:12]} does not match HEAD {expected_head[:12]}", {}
            continue

        if kind == "notes":
            if not is_pr_target:
                return False, f"outbox item {idx}: jflow:notes must target the pull request", {}
            if step == "check":
                return False, f"outbox item {idx}: check step cannot queue jflow:notes", {}
            for dkind, dval in note_directives(content):
                if dkind == "yes":
                    if (step == "answer" and bkind == "stuck" and ans_check_n is not None
                            and dval == f"supply check-{ans_check_n}"):
                        effects["supply_check"] = f"check-{ans_check_n}"
                        continue
                    return False, f"outbox item {idx}: step {step!r} cannot queue control directive 'Yes: {dval}'", {}
                if dkind == "checks_allowed":
                    if step == "answer" and bkind in ("cap", "carried", "edge") and dval >= 1:
                        effects["checks_allowed"] = dval
                        continue
                    return False, f"outbox item {idx}: step {step!r} cannot raise Checks allowed", {}
                if dkind == "live_done":
                    if step == "live" and live_authorized:
                        continue
                    return False, f"outbox item {idx}: step {step!r} cannot assert unauthorized Live done", {}
            continue

        if kind == "record":
            jm = JSON_BLOCK_RE.search(content)
            if not jm:
                return False, f"outbox item {idx}: jflow:record missing JSON block", {}
            try:
                rec = json.loads(jm.group(1))
            except ValueError:
                return False, f"outbox item {idx}: jflow:record holds invalid JSON", {}
            if not isinstance(rec, dict):
                return False, f"outbox item {idx}: jflow:record must be a JSON object", {}
            rec_step = rec.get("step")
            if rec_step in ("usage", "learning", "retrieval"):
                continue
            allowed_rec = {
                "build": {"build"} if not ask_first_unapproved else set(),
                "check": {"check"},
                "fix": {"fix"},
                "live": {"live"} if live_authorized else set(),
                "done": {"done"},
                "answer": {"accept"} if bkind in ("edge", "carried", "stuck", "cap") else set(),
            }[step]
            if rec_step not in allowed_rec:
                return False, f"outbox item {idx}: step {step!r} cannot queue record for step {rec_step!r}", {}
            if rec_step == "accept" and target_num != issue_s:
                return False, f"outbox item {idx}: accept record must target issue #{issue_s}", {}
            if rec_step == "done":
                effects["has_done_record"] = True

    return True, None, effects
