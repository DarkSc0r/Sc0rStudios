# Sc0rDev roadmap queue

Run these commands in the Sc0rDev directory with the Studio Python environment. The commands below assume PowerShell and a checkout named Sc0rStudios next to Sc0rDev.

```powershell
..\.venv\Scripts\python.exe -m sc0rdev queue import <path-to-roadmap.zip>
..\.venv\Scripts\python.exe -m sc0rdev queue status
..\.venv\Scripts\python.exe -m sc0rdev --config sc0rdev.local.json sandbox-check
..\.venv\Scripts\python.exe -m sc0rdev queue authorize S01 --repo ../Sc0rStudios --task <scope.json>
..\.venv\Scripts\python.exe -m sc0rdev --config sc0rdev.local.json queue run --repo ../Sc0rStudios --limit 1 --watch
```

Replace the angle-bracket arguments with actual paths. S01 is an example ID. Check the catalog and select an eligible, dependency-ready task first. The archive supplied with the request is already imported into the active installation. Identical reimports retain decisions and history. A different backlog requires a migration. Back up the private runs folder to retain queue history and evidence.

Authorization binds a reviewed task contract to its exact contents and the checkout commit. Authorize scopes after their dependencies clear, since intervening commits require renewed authorization. Start from one of the task JSON files for the contract format. Give every proposal a unique ID such as `roadmap-<lowercase-task-id>-<scope>`. Set the allowed files, acceptance checks, tests and repair count explicitly. Code scope requires the fixed `studio-unittest` check. High-risk and reviewer-assigned entries require independent review. A watcher can pick up authorized scopes in order when prerequisites clear. Stop it with Ctrl+C. Use `queue pause` and `queue resume` between runs. A revision change or exhausted repair budget stops the watcher and records the escalation.

Review proposals, test logs and patches under `runs/<run-id>/`. Use `approve <run-id>` for a passed proposal, integrate it separately, then use the following command with the actual commit and a review note describing what passed. High-risk work or already-implemented work can be credited with the same review command once its dependencies have been verified. Milestone gates require their own review. Keep evidence local.

```powershell
..\.venv\Scripts\python.exe -m sc0rdev queue verify <roadmap-id> --repo ../Sc0rStudios --revision <full-commit-id> --evidence "<test results and evidence references>"
```

## Windows controls

From the Sc0rDev directory run:

~~~powershell
.\Control-Sc0rDev.cmd start
.\Control-Sc0rDev.cmd pause
.\Control-Sc0rDev.cmd resume
.\Control-Sc0rDev.cmd status
~~~

Start opens the foreground watcher after a live isolation check. Keep Docker Desktop and local Ollama running. For the local Ollama service, set OLLAMA_NO_CLOUD=true before launching it. Pause and Resume can be issued from a second terminal between tasks. After stopping the watcher with Ctrl+C or restarting Windows, run Start again. The queue retains approvals, completed stages and repair budgets. Gaming mode defers runs, and the other profiles defer when CPU, memory, available VRAM metrics or disk cross their thresholds. The watcher neither invents approvals nor integrates patches.

## Isolation setup

Use an approved local Docker Desktop Linux engine and an already-installed Linux validation image. The image must supply `/usr/local/bin/python` and the Studio test dependencies. Build or obtain that image separately after reviewing its origin, dependencies and permissions. Copy `sc0rdev.example.json` to `sc0rdev.local.json` and enter the immutable image ID in `sandbox.image_id`. The runner uses that image without pulling or installing anything. Run `sandbox-check` and require it to pass before authorizing automatic execution.

The runner starts a fresh bounded container, with an offline network namespace, a non-root user, reduced privileges, a read-only root and a read-only copy of selected tracked source. Test scratch space is temporary. No Git metadata, recordings, config, or credentials are mounted. Existing tests stay protected from model edits. Treat test stdout as untrusted and review the actual diff even when tests pass.

## Recovery

Use `queue status` to locate an escalated entry and its local proposal report. For an isolation failure, fix the runtime and rerun `sandbox-check` before approving a fresh run ID against the current checkout commit. For a code or validation failure, review the recorded attempts, diff and test logs with Codex. Authorize a revised scope or record independently verified work with the commit and evidence. If an old worktree needs cleanup, use `rollback <run-id>`. This restores Sc0rDev-owned changes only and refuses rollback if they have been changed independently.

## Isolated proposals during a release hold

See [the Pillow release hold](PILLOW_RELEASE_HOLD.md). A reviewer records the security blocker with `queue hold-release <gate> --reason "<evidence>"`. The gate stays closed. With explicit owner approval, use `queue authorize <id> --repo <repo> --task <contract> --local-only` to queue a low-risk Studio frontend proposal under that hold. All other dependencies must be verified. This authorization allows proposal generation in the isolated runner. Formal task or milestone verification still requires the normal roadmap dependencies, and integration remains a separate human decision.

## Revisions and follow-up scopes

A watcher with a proposal awaiting review stays idle and reports the task requiring review. To reject a local draft and queue an explicitly authorized revision, supply a new run ID and use the original roadmap ID with the new contract. For the S01 navigation draft, the command is:

~~~powershell
..\.venv\Scripts\python.exe -m sc0rdev queue authorize S01 --repo ../Sc0rStudios --task tasks/roadmap-s01-current-page-r2.json --local-only --revision-note "The prior draft leaves aria-current on inactive navigation buttons."
~~~

Do not repeat the command after the revision has been queued. The first run's patch and logs stay available, and rejected attempts count against the original budget. The revision is still bound to an exact checkout commit and must retain or narrow the approved file scope. The watcher performs the same Docker baseline and post-change validation before it waits for review again.

Two additional low-risk S01 packets are ready for a later review decision:

- [Import picker hint](tasks/roadmap-s01-import-picker-hint.json) associates the existing reference-versus-copy hint with the file-picker button for keyboard and assistive technology users.
- [Narrow import form layout](tasks/roadmap-s01-import-layout.json) stacks the approved-music option and Create Episode control at mobile widths.

These are separate frontend scopes under S01, not new roadmap items. The persistent queue accepts one active S01 proposal at a time. The packets are drafts awaiting separate authorization after the current review and do not advance S02 through S05 or satisfy the real-media portion of S01.

## Standing S01 batch

Start now runs the standing batch on the isolated sc0rdev/unattended-s01 branch. The scope covers only the existing S01 navigation revision, file-picker hint and narrow import layout. It will not schedule medium/high-risk tasks, broaden scope, verify the roadmap gate, push, publish, or integrate into the source branch. Each checkpoint requires exact allowed replacements, existing Docker tests and a fresh structured local Ollama review. The navigation revision reuses its existing Ollama proposal with fresh isolated tests. Two independent follow-ups can continue if another packet is set aside. See runs/MORNING_REVIEW.md for the combined review. A browser image was not installed, so live browser checks remain pending.

## Rolling standing authorization

Run Control-Sc0rDev.cmd autonomous from the installed toolkit, or select Start Autonomous Development in the local dashboard. The private phone dashboard remains read-only by default. Pause and resume use the existing queue controls.

The standing policy binds independently useful, routine 0.2.2 slices to their roadmap proposal, exact source anchors and a versioned local approval receipt. The watcher maintains up to 25 dispatch slots and replenishes them with eligible reserve items. It records actual technical prerequisites separately from the formal release sequence. Completing a slice does not verify its parent or release milestone.

Each task edits one existing approved file and up to two exact anchors. A single Balanced-profile worker uses the pinned local model, fixed Docker unit and Chromium commands, and preliminary local review. The established per-proposal repair cap remains in force. Success creates an isolated Git checkpoint. Failure is parked and reported. The scoped Python validation helper follows the same constraints as frontend changes. Generated edits to existing tests, security controls, dependencies, settings, destructive internals, or the runner itself are outside this policy.

Read runs/AUTONOMOUS_REVIEW.md for the changing queue, checkpoints and escalation locations. Read runs/autonomous-roadmap-audit.json for the disposition of all imported proposals. New execution scopes or altered catalog contents require another review of the exact bindings before the existing standing authorization can cover them. Report and approval files stay local. The Pillow stable release hold stays active.
