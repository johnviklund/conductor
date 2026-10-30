#!/usr/bin/env python3
"""Read next-step JSON on stdin; print ordered T3 targets. Requires Python 3 only."""
import json
import sys


def targets(step):
    result = []
    for entry in [step.get("model"), *step.get("fallback", [])]:
        if not entry:
            continue
        vendor, name = entry.get("vendor"), entry.get("name", "")
        if vendor == "Anthropic":
            provider, option = "claudeAgent", "effort"
            model = "claude-" + name.lower().replace(" ", "-").replace(".", "-")
        elif vendor == "OpenAI":
            provider, option = "codex", "reasoningEffort"
            model = name.lower().replace(" ", "-")
        else:
            continue
        result.append({"providerInstanceId": provider, "model": model,
                       "options": {option: entry["effort"]}})
    return result


def main():
    step = {}
    try:
        step = json.load(sys.stdin)
        result = targets(step)
        if not result:
            raise ValueError("no model maps to a T3 target")
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        key = step.get("key", "unknown") if isinstance(step, dict) else "unknown"
        print(f"{key}: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
