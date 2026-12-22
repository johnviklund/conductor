# Preserve executable paths in ConductorTests.hide_tool with exec forwarders
Applies when: Shadowing a PATH directory with symlinks broke Git wrappers that resolve ../libexec/git relative to $0.
Root cause: Symlinking sibling executables into a temporary directory changed their invocation paths, causing wrappers to look for companion files in the shadow directory.
Fix: Use thin shell forwarders in ConductorTests.hide_tool that exec each original executable by absolute path. Keep regression coverage for invocation-relative Git wrappers in test_hide_tool_path_layouts.
Evidence: dream:github/johnviklund/conductor/issues/45#comment-7877350596
Occurrences: 1 · Last confirmed: 2026-12-20 · Status: active
