# Security

Studio listens on loopback and allows Ollama on loopback only. Its local file operations assume a trusted desktop user. Keep Studio and Ollama on loopback. Sc0rDev's separate read-only monitor may use authenticated private Tailscale Serve access with an explicit owner configuration. Report security issues privately through the repository's security reporting channel or contact the maintainer directly. Include a reproducible description with sample or synthetic data.

Keep recordings, voiceovers, local tracks, credentials, model files and generated outputs out of Git. The release builder uses an explicit source allowlist. Deleting a project requires a preview and confirmation. A folder containing protected imported copies or voiceovers must be archived rather than permanently removed through Studio.
