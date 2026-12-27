# Security boundaries

Sc0rDev uses the controlled-patch fallback. The model receives data and returns JSON. It has no tools, filesystem handle, shell, package installation, network actions or Git commands. Loopback is used directly without proxies. Models reporting remote fields or cloud names are excluded; for the strongest guarantee run Ollama with OLLAMA_NO_CLOUD=true on a trusted local host.

Worktrees organize edits but provide no security sandbox. Generated code can execute only through the configured Docker adapter after a live isolation check. The optional --trust-baseline flag explicitly authorizes an existing committed test suite before changes; use it only for a locally trusted repository. Repository text is not trusted as an instruction even when baseline execution has been authorized. Model edits are confined to existing allowlisted UTF-8 text files; security, CI, test and dependency paths, links, drives, and traversal are denied. No automatic network or dependency actions are accepted.

The cache and Git diff may contain private context. Keep them local. The credential filter only catches common patterns. Do not paste an escalation package into any external service without inspecting it manually. Recover by rerunning the same task or by rolling back task-owned files; do not reset the source worktree.


## Isolated generated-code validation

A local Docker Linux engine and a trusted, immutable, preinstalled validation image are required for generated-code execution. The runner validates the container policy before starting and runs a guest canary against filesystem and network controls. Per-task execution is offline and receives only bounded, curated text in a read-only mount. The engine endpoint is local. The runner does not expose the Docker socket to the guest or inherit host application credentials.

An unavailable or failed setup blocks execution. The Docker engine and image are trusted infrastructure. A passing probe gives evidence for the configured controls and is not a guarantee against kernel or container runtime vulnerabilities. Guest test output can be influenced by generated code, so human review remains required. Validate only approved changes and keep private footage and credentials out of the checkout.
