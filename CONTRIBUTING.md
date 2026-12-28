# Contributing

Run `git status --short --branch` before editing. Preserve unrelated changes. Use `main` for stable releases and `develop` for active beta work. Use `feature/*` and `fix/*` only for larger independent changes. Keep commits scoped and descriptive.

Use a private local workspace for content and generated files. Run the unit tests and syntax checks in the README. Real-media and local inference tests are opt-in. Update the changelog and status checkpoint with verified outcomes.

Before any public push, inspect `git diff --cached`, confirm the file list, and review the secret scan. Ask before publishing previously private code. Avoid rewriting remote history.


For future synchronization, review the full diff and acceptance evidence, then run tools/sync_reviewed_checkpoint.py from a clean development checkout with --reviewed-commit set to the full approved HEAD. The default is a dry run. Add --push only after authorizing that exact checkpoint. The command scans its history and identity metadata, runs the unit suites and JavaScript syntax checks, and verifies the remote branch accepts a fast-forward. Review browser and real-media evidence separately where applicable. The runner never publishes automatically.
