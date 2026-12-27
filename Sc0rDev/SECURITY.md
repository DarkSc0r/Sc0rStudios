# Security boundaries

Sc0rDev uses the controlled-patch fallback. The model receives data and returns JSON. It has no tools, filesystem handle, shell, package installation, network actions or Git commands. Loopback is used directly without proxies. Models reporting remote fields or cloud names are excluded; for the strongest guarantee run Ollama with OLLAMA_NO_CLOUD=true on a trusted local host.

Worktrees organize edits but provide no security sandbox. Generated code is never executed by Sc0rDev. The optional --trust-baseline flag explicitly authorizes an existing committed test suite before changes; use it only for a locally trusted repository. Repository text is not trusted as an instruction even when baseline execution has been authorized. Model edits are confined to existing allowlisted UTF-8 text files; security, CI, test and dependency paths, links, drives, and traversal are denied. No automatic network or dependency actions are accepted.

The cache and Git diff may contain private context. Keep them local. The credential filter only catches common patterns. Do not paste an escalation package into any external service without inspecting it manually. Recover by rerunning the same task or by rolling back task-owned files; do not reset the source worktree.
