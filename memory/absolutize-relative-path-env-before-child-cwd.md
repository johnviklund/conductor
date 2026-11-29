# Anchor relative config paths before changing the child working directory
Applies when: The parent found the GitHub-mode config, while a child started in the target repo fell back to local mode. A first fix selected the wrong config for a path containing link/../.
Root cause: Children resolved the inherited relative path from a different directory. os.path.abspath collapsed link/.. before the filesystem resolved the symlink.
Fix: For a relative path, use os.path.join(os.getcwd(), value) before launching children. Pass the resulting path to each child and test both an ordinary relative path and a symlink followed by a parent component.
Evidence: dream:jflow/conductor/conductor-github-mode
Occurrences: 1 · Last confirmed: 2026-11-29 · Status: active
