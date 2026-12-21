"""Caller-supplied policy enforcement for conductor: versioned policy loading, host-only persistence,
monotonic narrowing on resume, sandbox intersection, enforcing-CLI checks, bound local-only route
verification, and safe denial reporting without sensitive leaks.

Standard library only, Python 3.9+.
"""
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import urllib.parse
from pathlib import Path

import conductor_guards as guards

POLICY_SCHEMA_VERSION = 1
POLICY_TOP_KEYS = frozenset({"schema_version", "permissions", "sandbox"})
KNOWN_PERMISSIONS = frozenset({"hosted_agents", "jev", "github", "git_push"})
POLICY_SANDBOX_KEYS = frozenset({
    "required", "allowed_hosts", "allow_write", "deny_read",
    "allow_unix_sockets", "allow_local_unix_sockets",
})
ROUTE_KEYS = frozenset({"local_only", "cli", "models", "endpoint", "endpoint_env", "env"})
SANDBOX_ENFORCING_CLIS = frozenset({"claude", "codex", "copilot"})
VALID_CLIS = frozenset({"claude", "codex", "copilot", "antigravity"})
LOCKED_PATHS = ("~/.ssh", "~/.config/gh")
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SAFE_CAP_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,47}$")
HOST_RE = re.compile(r"^[A-Za-z0-9._:*\[\]-]+$")
SECRET_RE = re.compile(
    r"(?<![\w-])(?:sk-ant-|sk-(?=[\w-]*\d|\w+(?![\w-]))[A-Za-z0-9_-]{20,}|gh[pousr]_|AKIA)"
    r"|[A-Za-z0-9_+/=]{40,}"
)
PROXY_ENV_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
BASE_URL_ENV_VARS = (
    "OPENAI_BASE_URL", "OPENAI_API_BASE", "ANTHROPIC_BASE_URL",
    "GEMINI_API_BASE", "GOOGLE_GEMINI_BASE_URL", "COPILOT_API_URL",
    "COPILOT_PROVIDER_BASE_URL",
)
# Only environment bindings actually honored by each real CLI.
# Codex ignores OPENAI_API_BASE and OPENAI_BASE_URL and is bound via conductor's -c / CODEX_CONFIG overrides.
# Antigravity (agy) has no local-only provider override and is always treated as hosted.
CLI_ENDPOINT_ENVS = {
    "claude": ("ANTHROPIC_BASE_URL",),
    "copilot": ("COPILOT_PROVIDER_BASE_URL",),
}
CONFIG_BOUND_CLIS = frozenset({"codex"})
HOSTED_ONLY_CLIS = frozenset({"antigravity"})
URL_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
DENY_REASONS = {
    "hosted_agents": "hosted agents are denied by policy",
    "jev": "jev is denied by policy",
    "github": "github access is denied by policy",
    "git_push": "git push is denied by policy",
}
LOCAL_VERIFY_TIMEOUT = 2
MAX_LOCAL_REDIRECTS = 3


def sanitize_capability(capability):
    """Return capability if it is a safe short identifier without secret-like patterns, else unknown_permission."""
    if (isinstance(capability, str) and SAFE_CAP_RE.fullmatch(capability)
            and not SECRET_RE.search(capability)):
        return capability
    return "unknown_permission"


class PolicyDenial(Exception):
    """Raised when a policy rejects an action, route, CLI, or policy update. Carries only safe text."""

    def __init__(self, capability, reason):
        self.capability = sanitize_capability(capability)
        self.reason = reason
        super().__init__(f"policy denied ({self.capability}): {self.reason}")


def _norm_path(path_str):
    return Path(path_str).expanduser().resolve(strict=False)


def _path_within(child, parent):
    c, p = _norm_path(child), _norm_path(parent)
    return c == p or c.is_relative_to(p)


def _is_within_any(candidate, roots):
    for root in roots:
        if candidate == root or candidate.is_relative_to(root):
            return True
    return False


def _forbidden_roots(repo, git_dir, common_git_dir):
    roots = {
        Path(os.path.normpath(str(p))) for p in (repo, git_dir, common_git_dir)
    } | {
        Path(p).resolve() for p in (repo, git_dir, common_git_dir)
    }
    common_res = Path(common_git_dir).resolve()
    if common_res.name == ".git":
        roots.add(common_res.parent)
    return roots


def ensure_trusted_path(file_path, repo, git_dir, common_git_dir, *, capability="policy",
                        reason_inside="policy path is inside repository or git directory",
                        reason_unreadable="policy file cannot be read"):
    """Ensure file_path (and its resolved symlink target) lies outside repo, git_dir, and common_git_dir."""
    if not isinstance(file_path, str) or not file_path.strip() or file_path.splitlines() != [file_path]:
        raise PolicyDenial(capability, reason_unreadable)
    raw = Path(os.path.join(os.getcwd(), os.path.expanduser(file_path)))
    roots = _forbidden_roots(repo, git_dir, common_git_dir)
    lexical = Path(os.path.normpath(str(raw)))
    resolved = raw.resolve(strict=False)
    if _is_within_any(lexical, roots) or _is_within_any(resolved, roots):
        raise PolicyDenial(capability, reason_inside)
    if not resolved.is_file():
        raise PolicyDenial(capability, reason_unreadable)
    return resolved


def check_config_path_trusted(config_path, repo, git_dir, common_git_dir):
    """When a policy is active, reject a --config / $CONDUCTOR_CONFIG file inside repo or .git."""
    if not config_path:
        return
    ensure_trusted_path(
        config_path, repo, git_dir, common_git_dir,
        capability="policy",
        reason_inside="config override path is inside repository or git directory",
        reason_unreadable="config file cannot be read",
    )


def _validate_path_list(items, *, allow_none, reject_locked=False):
    if items is None:
        if allow_none:
            return None
        raise PolicyDenial("sandbox", "policy sandbox path list must be a list")
    if not isinstance(items, list):
        raise PolicyDenial("sandbox", "policy sandbox path list must be a list")
    out = []
    for item in items:
        if (not isinstance(item, str) or not item.strip() or item.splitlines() != [item]
                or not item.startswith(("/", "~/")) or SECRET_RE.search(item)):
            raise PolicyDenial("sandbox", "policy sandbox path entry is invalid")
        if reject_locked and any(_path_within(item, locked) for locked in LOCKED_PATHS):
            raise PolicyDenial("sandbox", "policy allow_write reaches a locked directory")
        out.append(item)
    return list(dict.fromkeys(out))


def _validate_host_list(items):
    if items is None:
        return None
    if not isinstance(items, list):
        raise PolicyDenial("sandbox", "policy allowed_hosts must be a list or null")
    out = []
    for item in items:
        if (not isinstance(item, str) or not item.strip() or item.splitlines() != [item]
                or not HOST_RE.fullmatch(item) or SECRET_RE.search(item)):
            raise PolicyDenial("sandbox", "policy allowed_hosts entry is invalid")
        out.append(item)
    return list(dict.fromkeys(out))


def validate_policy(data):
    """Validate and normalize a versioned policy JSON object. Fails closed on unknown keys or permissions."""
    if not isinstance(data, dict):
        raise PolicyDenial("policy", "policy file must contain a JSON object")
    if type(data.get("schema_version")) is not int or data.get("schema_version") != POLICY_SCHEMA_VERSION:
        raise PolicyDenial("policy", "policy file needs schema_version 1")
    extra_top = set(data) - POLICY_TOP_KEYS
    if extra_top:
        raise PolicyDenial("policy", "policy file contains unknown key")

    raw_perms = data.get("permissions", {})
    if not isinstance(raw_perms, dict):
        raise PolicyDenial("policy", "policy permissions must be an object")
    for key, val in raw_perms.items():
        if key not in KNOWN_PERMISSIONS:
            raise PolicyDenial(key, "policy file contains unknown permission")
        if type(val) is not bool:
            raise PolicyDenial(key, "permission value must be true or false")
    perms = {k: raw_perms.get(k, True) for k in sorted(KNOWN_PERMISSIONS)}

    raw_sb = data.get("sandbox", {})
    if not isinstance(raw_sb, dict):
        raise PolicyDenial("sandbox", "policy sandbox must be an object")
    extra_sb = set(raw_sb) - POLICY_SANDBOX_KEYS
    if extra_sb:
        raise PolicyDenial("sandbox", "policy file contains unknown sandbox key")
    required = raw_sb.get("required", False)
    if type(required) is not bool:
        raise PolicyDenial("sandbox", "policy sandbox required must be true or false")
    allow_local_unix = raw_sb.get("allow_local_unix_sockets", True)
    if type(allow_local_unix) is not bool:
        raise PolicyDenial("sandbox", "policy sandbox allow_local_unix_sockets must be true or false")
    sandbox = {
        "required": required,
        "allowed_hosts": _validate_host_list(raw_sb.get("allowed_hosts")),
        "allow_write": _validate_path_list(raw_sb.get("allow_write"), allow_none=True, reject_locked=True),
        "deny_read": _validate_path_list(raw_sb.get("deny_read", []), allow_none=False),
        "allow_unix_sockets": _validate_path_list(raw_sb.get("allow_unix_sockets"), allow_none=True),
        "allow_local_unix_sockets": allow_local_unix,
    }
    return {"schema_version": POLICY_SCHEMA_VERSION, "permissions": perms, "sandbox": sandbox}


def _load_policy_json(path, invalid_reason):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        raise PolicyDenial("policy", invalid_reason)
    return validate_policy(data)


def check_not_widened(saved, candidate):
    """Ensure candidate is equal to or tighter than saved on every permission and sandbox ceiling."""
    for perm in sorted(KNOWN_PERMISSIONS):
        if not saved["permissions"][perm] and candidate["permissions"][perm]:
            raise PolicyDenial(perm, "policy widens saved permission")
    s_sb, c_sb = saved["sandbox"], candidate["sandbox"]
    if s_sb["required"] and not c_sb["required"]:
        raise PolicyDenial("sandbox", "policy widens saved sandbox requirement")
    if not s_sb["allow_local_unix_sockets"] and c_sb["allow_local_unix_sockets"]:
        raise PolicyDenial("sandbox", "policy widens saved local unix socket limit")
    if s_sb["allowed_hosts"] is not None:
        if c_sb["allowed_hosts"] is None:
            raise PolicyDenial("sandbox", "policy widens saved allowed_hosts limit")
        saved_hosts = {h.lower() for h in s_sb["allowed_hosts"]}
        cand_hosts = {h.lower() for h in c_sb["allowed_hosts"]}
        if not cand_hosts <= saved_hosts:
            raise PolicyDenial("sandbox", "policy widens saved allowed_hosts limit")
    if s_sb["allow_write"] is not None:
        if c_sb["allow_write"] is None:
            raise PolicyDenial("sandbox", "policy widens saved allow_write limit")
        for cand_p in c_sb["allow_write"]:
            if not any(_path_within(cand_p, saved_p) for saved_p in s_sb["allow_write"]):
                raise PolicyDenial("sandbox", "policy widens saved allow_write limit")
    for saved_d in s_sb["deny_read"]:
        if not any(_path_within(saved_d, cand_d) for cand_d in c_sb["deny_read"]):
            raise PolicyDenial("sandbox", "policy widens saved deny_read limit")
    if s_sb["allow_unix_sockets"] is not None:
        if c_sb["allow_unix_sockets"] is None:
            raise PolicyDenial("sandbox", "policy widens saved allow_unix_sockets limit")
        saved_socks = {_norm_path(s) for s in s_sb["allow_unix_sockets"]}
        cand_socks = {_norm_path(s) for s in c_sb["allow_unix_sockets"]}
        if not cand_socks <= saved_socks:
            raise PolicyDenial("sandbox", "policy widens saved allow_unix_sockets limit")


def resolve_policy(policy_file, saved_path, *, repo, git_dir, common_git_dir, sandbox_marker, persist=True):
    """Load saved policy and optional --policy FILE; enforce trust and monotonic narrowing; optionally persist."""
    saved = (_load_policy_json(saved_path, "saved policy state is invalid")
             if saved_path is not None and saved_path.exists() else None)
    if policy_file is None:
        return saved
    if sandbox_marker:
        raise PolicyDenial("policy", "policy override is blocked in sandbox context")
    resolved = ensure_trusted_path(policy_file, repo, git_dir, common_git_dir)
    candidate = _load_policy_json(resolved, "policy file is not valid JSON")
    if saved is not None:
        check_not_widened(saved, candidate)
    if persist and saved_path is not None:
        guards.atomic_write_json(saved_path, candidate)
    return candidate


def has_sandbox_constraints(policy):
    """True when policy imposes any sandbox requirement or ceiling."""
    if policy is None:
        return False
    sb = policy["sandbox"]
    return bool(
        sb["required"]
        or sb["allowed_hosts"] is not None
        or sb["allow_write"] is not None
        or sb["deny_read"]
        or sb["allow_unix_sockets"] is not None
        or not sb["allow_local_unix_sockets"]
    )


def _intersect_paths(host_paths, policy_paths):
    """Intersect two directory/path allowlists, keeping whichever side is narrower when one contains the other."""
    out = []
    for host_p in host_paths:
        for pol_p in policy_paths:
            if _path_within(host_p, pol_p):
                out.append(host_p)
            elif _path_within(pol_p, host_p):
                out.append(pol_p)
    return list(dict.fromkeys(out))


def intersect_sandbox(box, policy):
    """Intersect host sandbox config box with active policy sandbox ceilings."""
    if policy is None:
        return box
    sb = policy["sandbox"]
    constrained = has_sandbox_constraints(policy)
    enabled = bool(box["enabled"]) or bool(sb["required"]) or constrained
    allow_local_unix = bool(box["allow_local_unix_sockets"]) and bool(sb["allow_local_unix_sockets"])
    if sb["allowed_hosts"] is None:
        hosts = list(box["hosts"])
    else:
        allowed_hosts = {h.lower() for h in sb["allowed_hosts"]}
        hosts = [h for h in box["hosts"] if h.lower() in allowed_hosts]
    git_dirs = list(box["git_dirs"])
    extra_write = [p for p in box["write"] if p not in git_dirs]
    kept_write = extra_write if sb["allow_write"] is None else _intersect_paths(extra_write, sb["allow_write"])
    write = list(dict.fromkeys(git_dirs + kept_write))
    deny = list(dict.fromkeys(box["deny"] + sb["deny_read"]))
    sockets = list(box["sockets"]) if sb["allow_unix_sockets"] is None else _intersect_paths(box["sockets"], sb["allow_unix_sockets"])
    return {
        "enabled": enabled,
        "allow_local_unix_sockets": allow_local_unix,
        "hosts": hosts,
        "write": write,
        "deny": deny,
        "sockets": sockets,
        "git_dirs": git_dirs,
    }


def check_cli_sandbox_enforcement(cli, policy):
    """Refuse CLIs that cannot enforce policy sandbox limits before any data leaves."""
    if has_sandbox_constraints(policy) and cli not in SANDBOX_ENFORCING_CLIS:
        raise PolicyDenial("sandbox", "cli cannot enforce policy sandbox limits")


def require_permission(policy, capability):
    """Fail closed on any unknown capability, or when an active policy denies a known capability."""
    if not isinstance(capability, str) or capability not in KNOWN_PERMISSIONS:
        raise PolicyDenial(capability, "unknown required permission")
    if policy is None:
        return
    if not policy["permissions"].get(capability, False):
        raise PolicyDenial(capability, DENY_REASONS[capability])


def validate_routes(routes, clis):
    """Validate host config's routes mapping; return error string or None."""
    if not isinstance(routes, dict):
        return "routes must be an object"
    for vendor, entry in routes.items():
        if not isinstance(vendor, str) or not vendor.strip() or vendor.splitlines() != [vendor]:
            return "routes keys must be non-empty single-line vendor names"
        if not isinstance(entry, dict):
            return f"routes.{vendor} must be an object"
        bad = sorted(set(entry) - ROUTE_KEYS)
        if bad:
            return f"routes.{vendor}.{bad[0]} is not a route key; use {', '.join(sorted(ROUTE_KEYS))}"
        if type(entry.get("local_only")) is not bool:
            return f"routes.{vendor}.local_only must be true or false"
        cli = entry.get("cli")
        if cli is not None:
            if not isinstance(cli, str) or cli not in VALID_CLIS:
                return f"routes.{vendor}.cli must be one of {', '.join(sorted(VALID_CLIS))}"
            mapped = clis.get(vendor)
            if mapped and mapped != cli:
                return f"routes.{vendor}.cli does not match clis.{vendor}"
        models = entry.get("models")
        if models is not None:
            if (not isinstance(models, list) or not models
                    or not all(isinstance(m, str) and m.strip() and m.splitlines() == [m] for m in models)):
                return f"routes.{vendor}.models must be a non-empty list of model names"
        endpoint = entry.get("endpoint")
        if entry["local_only"] and not endpoint:
            return f"routes.{vendor}.endpoint is required when local_only is true"
        if endpoint is not None:
            if (not isinstance(endpoint, str) or not endpoint.strip()
                    or endpoint.splitlines() != [endpoint] or SECRET_RE.search(endpoint)):
                return f"routes.{vendor}.endpoint must be a single-line URL without secrets"
        endpoint_env = entry.get("endpoint_env")
        if endpoint_env is not None:
            if not isinstance(endpoint_env, str) or not ENV_NAME_RE.fullmatch(endpoint_env):
                return f"routes.{vendor}.endpoint_env must be a valid environment variable name"
        route_env = entry.get("env", {})
        if not isinstance(route_env, dict):
            return f"routes.{vendor}.env must be an object"
        for k, v in route_env.items():
            if not isinstance(k, str) or not ENV_NAME_RE.fullmatch(k):
                return f"routes.{vendor}.env holds an invalid variable name"
            if not isinstance(v, str) or v.splitlines() != [v] or SECRET_RE.search(v):
                return f"routes.{vendor}.env.{k} must be a single-line value without secrets"
    return None


def _parse_loopback_url(url, *, reason_non_local):
    """Parse an http/https URL, verify no credentials, and resolve its host to loopback-only IPs."""
    if not isinstance(url, str) or not url.strip() or url.splitlines() != [url]:
        raise PolicyDenial("hosted_agents", reason_non_local)
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise PolicyDenial("hosted_agents", reason_non_local)
    if parsed.username is not None or parsed.password is not None:
        raise PolicyDenial("hosted_agents", reason_non_local)
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        raise PolicyDenial("hosted_agents", reason_non_local)
    host = parsed.hostname
    ips = _resolve_loopback_ips(host, port, reason_non_local=reason_non_local)
    return parsed, host, port, ips


def _resolve_loopback_ips(host, port, *, reason_non_local):
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        addr = None
    if addr is not None:
        if not addr.is_loopback:
            raise PolicyDenial("hosted_agents", reason_non_local)
        return [str(addr)]
    low = host.rstrip(".").lower()
    if low != "localhost" and not low.endswith(".localhost"):
        raise PolicyDenial("hosted_agents", reason_non_local)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise PolicyDenial("hosted_agents", reason_non_local)
    ips = []
    for _, _, _, _, sockaddr in infos:
        ip_str = sockaddr[0].split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            raise PolicyDenial("hosted_agents", reason_non_local)
        if not ip.is_loopback:
            raise PolicyDenial("hosted_agents", reason_non_local)
        if ip_str not in ips:
            ips.append(ip_str)
    if not ips:
        raise PolicyDenial("hosted_agents", reason_non_local)
    return ips


def verify_local_endpoint(endpoint):
    """Verify endpoint resolves only to loopback and does not redirect to a non-local destination."""
    current = endpoint
    for _ in range(MAX_LOCAL_REDIRECTS + 1):
        parsed, host, port, ips = _parse_loopback_url(
            current, reason_non_local="local route endpoint is not local loopback"
        )
        target = parsed.path or "/"
        if parsed.query:
            target = f"{target}?{parsed.query}"
        host_header = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        status, location = _probe_loopback_http(parsed.scheme, ips[0], port, target, host_header)
        if 300 <= status < 400:
            if not location:
                raise PolicyDenial("hosted_agents", "local route redirects to non-local destination")
            nxt = urllib.parse.urljoin(current, location)
            _parse_loopback_url(nxt, reason_non_local="local route redirects to non-local destination")
            current = nxt
            continue
        return
    raise PolicyDenial("hosted_agents", "local route redirects to non-local destination")


def _probe_loopback_http(scheme, ip, port, target, host_header):
    """Send a minimal no-redirect HEAD (falling back to GET on 405/501) directly to a loopback IP."""
    for method in ("HEAD", "GET"):
        conn = None
        try:
            if scheme == "https":
                conn = http.client.HTTPSConnection(ip, port, timeout=LOCAL_VERIFY_TIMEOUT,
                                                   context=ssl.create_default_context())
            else:
                conn = http.client.HTTPConnection(ip, port, timeout=LOCAL_VERIFY_TIMEOUT)
            conn.request(method, target, headers={"Host": host_header, "Connection": "close"})
            resp = conn.getresponse()
            status = resp.status
            location = resp.getheader("Location")
            resp.read(0)
            if method == "HEAD" and status in (405, 501):
                continue
            return status, location
        except (OSError, http.client.HTTPException, ssl.SSLError):
            raise PolicyDenial("hosted_agents", "local route destination is unreachable")
        finally:
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass
    return 200, None


def _reload_routes_from_config(config_path, fallback_routes, clis):
    """Re-read routes from the host config file before each call so mid-run route edits cannot bypass policy."""
    if not config_path:
        return fallback_routes
    try:
        data = json.loads(Path(config_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        raise PolicyDenial("hosted_agents", "local route config cannot be read")
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise PolicyDenial("hosted_agents", "local route config is invalid")
    routes = data.get("routes", {})
    if validate_routes(routes, clis):
        raise PolicyDenial("hosted_agents", "local route config is invalid")
    return routes


def _canonical_endpoint(url):
    parsed = urllib.parse.urlsplit(url.strip())
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return (parsed.scheme.lower(), (parsed.hostname or "").lower(), port, parsed.path or "/", parsed.query)


def _resolve_verified_local_route(policy, config, seat, cli, *, config_path=None, base_env=None):
    """Verify sandbox enforcement and local-only route binding; return (extra_env, local_endpoint_or_None)."""
    check_cli_sandbox_enforcement(cli, policy)
    vendor = seat["vendor"]
    routes = config.get("routes") or {}
    if policy is None or policy["permissions"]["hosted_agents"]:
        route = routes.get(vendor)
        return (_route_env(route) if isinstance(route, dict) else {}), None

    # Hosted agents are denied: re-read host config routes if present, require bound local_only route,
    # verify its local destination, and require a binding the real CLI honors.
    if cli in HOSTED_ONLY_CLIS:
        raise PolicyDenial("hosted_agents", "cli has no local-only destination binding")
    live_routes = _reload_routes_from_config(config_path, routes, config.get("clis") or {})
    route = live_routes.get(vendor)
    if not isinstance(route, dict) or not route.get("local_only"):
        raise PolicyDenial("hosted_agents", "hosted agents are denied by policy")
    if route.get("cli") and route["cli"] != cli:
        raise PolicyDenial("hosted_agents", "local route cli mismatch")
    if route.get("models") is not None and seat["model"] not in route["models"]:
        raise PolicyDenial("hosted_agents", "local route model is not bound")
    endpoint = route.get("endpoint")
    if not endpoint:
        raise PolicyDenial("hosted_agents", "local route endpoint is missing")
    verify_local_endpoint(endpoint)

    extra_env = _route_env(route)
    for val in extra_env.values():
        if URL_SCHEME_RE.match(val.strip()):
            _parse_loopback_url(val, reason_non_local="local route environment points to non-local destination")
    merged_env = dict(os.environ if base_env is None else base_env)
    merged_env.update(extra_env)
    for var in (*PROXY_ENV_VARS, *BASE_URL_ENV_VARS):
        val = merged_env.get(var, "").strip()
        if val:
            _parse_loopback_url(val, reason_non_local="local route environment points to non-local destination")

    if cli in CONFIG_BOUND_CLIS:
        if route.get("endpoint_env"):
            raise PolicyDenial("hosted_agents", "local route does not bind cli destination")
        return extra_env, endpoint

    cli_vars = CLI_ENDPOINT_ENVS.get(cli, ())
    bound_vars = [v for v in cli_vars if extra_env.get(v, "").strip()]
    if not bound_vars:
        raise PolicyDenial("hosted_agents", "local route does not bind cli destination")
    if cli == "copilot" and merged_env.get("COPILOT_PROVIDERS_CONFIG", "").strip():
        raise PolicyDenial("hosted_agents", "local route environment overrides cli destination")
    expected_ep = _canonical_endpoint(endpoint)
    for var in cli_vars:
        val = merged_env.get(var, "").strip()
        if val and _canonical_endpoint(val) != expected_ep:
            raise PolicyDenial("hosted_agents", "local route destination binding mismatch")
    return extra_env, endpoint


def verify_seat_route(policy, config, seat, cli, *, config_path=None, base_env=None):
    """Enforce sandbox capability and hosted vs bound local-only route before every CLI call.
    Returns a dict of route environment variables to merge into the child process environment.
    """
    extra_env, _ = _resolve_verified_local_route(
        policy, config, seat, cli, config_path=config_path, base_env=base_env,
    )
    return extra_env


def verify_seat_binding(policy, config, seat, cli, *, config_path=None, base_env=None):
    """Return (route_env, local_endpoint) after enforcing sandbox capability and local-only route binding."""
    return _resolve_verified_local_route(
        policy, config, seat, cli, config_path=config_path, base_env=base_env,
    )


def _route_env(route):
    out = dict(route.get("env") or {})
    if route.get("endpoint_env") and route.get("endpoint"):
        out[route["endpoint_env"]] = route["endpoint"]
    return out
