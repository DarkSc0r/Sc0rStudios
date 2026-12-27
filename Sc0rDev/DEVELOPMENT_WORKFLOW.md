# Workflow

From the Sc0rDev folder, run:

    Start-Sc0rDev.cmd models
    Start-Sc0rDev.cmd run --repo ..\Sc0rStudios --task tasks/studio-import.json --trust-baseline
    Start-Sc0rDev.cmd status studio-clip-import-docs
    Start-Sc0rDev.cmd rollback studio-clip-import-docs

The repository is selected explicitly. The CLI uses a detached worktree rooted at the current committed HEAD. Dirty source work is recorded but excluded from the model context and retained. The worktree, original baseline commit, context, validation output, attempts and proposed diff live under runs/. Use a fresh task ID for a changed brief. The same ID resumes a nonterminal interruption. Rollback checks hashes first and leaves unrelated edits intact.

Set --config before the subcommand to use a private configuration. endpoint accepts only loopback HTTP. timeout_seconds and context_tokens limit inference. profiles gate memory, CPU and disk; edit role candidates and optional role_instructions to tune the model. Gaming mode defers local inference. Use --state to persist reports in a separate trusted directory.

A successful proposal stops at Awaiting approval. Inspect changes.patch, report.json, and baseline-tests.log. For documentation only, approve records a local decision and checks the diff has not changed. It does not commit or merge. To apply, use your normal Git review process. Code proposals must be tested independently inside genuine process isolation before being adopted. When the runner blocks, read report.json and fix the blocker or submit a smaller task.
