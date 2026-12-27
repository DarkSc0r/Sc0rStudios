# Contributing

Run `git status --short --branch` before editing. Preserve unrelated changes. Use `main` for stable releases and `develop` for active beta work. Use `feature/*` and `fix/*` only for larger independent changes. Keep commits scoped and descriptive.

Use a private local workspace for content and generated files. Run the unit tests and syntax checks in the README. Real-media and local inference tests are opt-in. Update the changelog and status checkpoint with verified outcomes.

Before any public push, inspect `git diff --cached`, confirm the file list, and review the secret scan. Ask before publishing previously private code. Avoid rewriting remote history.
