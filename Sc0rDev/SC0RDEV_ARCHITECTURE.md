# Sc0rDev 0.1.0 architecture

The standalone Python CLI has no extra dependencies. The module works with a selected Git repository, independent of Studio. A task is JSON specifying scope, risk, requirements, deterministic acceptance, trusted baseline checks, command names, repair budget, completion and escalation rules.

- provider.py handles local Ollama discovery, JSON-schema inference and unloading. Roles select explicit model candidates and can append role instructions. It never pulls models or tries another provider.
- repository.py uses fixed command construction, filtered environment, Git worktrees, an allowlist and bounded context retrieval. It ranks tracked files using scope, names and documentation. It caches the selected snapshot in the task directory.
- tasks.py plans and produces exact text replacements, checks scope and anchors, validates Python/JSON syntax without execution, retries failure, writes reports and tracks hashes for safe rollback.
- resources.py applies Gaming, Balanced or Overnight checks. A process-held lock keeps runs sequential. Windows RAM/CPU and dedicated GPU telemetry are used when available. Overnight is a capacity profile, not a Windows scheduled task.

## Tool selection

Aider supports local Ollama, Git-oriented edits and scripted operation. Its edit/test loop is a useful future adapter, but direct execution of generated source would require additional isolation. OpenCode supports local providers and supports command permission rules. Those rules are application-level controls rather than OS containment. Continue supports local model configurations and editor/CLI workflows. Its larger integration surface did not help the initial constrained patch workflow. Aider and OpenCode use Apache-2.0 and MIT respectively; check the chosen upstream release license before redistribution. Continue's repository documents its Apache-2.0 license. None was installed.

References: https://aider.chat/docs/llms/ollama.html · https://aider.chat/docs/scripting.html · https://opencode.ai/docs/permissions/ · https://docs.continue.dev/customize/model-providers/top-level/ollama
