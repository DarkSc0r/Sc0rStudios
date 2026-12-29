"""Ollama transport. The model has no tool interface."""
import http.client
import json
import time
from urllib.parse import urlsplit

class ModelUnavailable(RuntimeError):
    """No approved local model is currently usable."""


def configured_model(provider, settings, role, max_gb, *, installed=None):
    if installed is None:
        try:
            installed = provider.models()
        except (OSError, RuntimeError, ValueError, http.client.HTTPException) as exc:
            raise ModelUnavailable("Cannot discover local Ollama models") from exc
    for choice in settings.get("roles", {}).get(role, ()):
        name = choice["name"]
        if (name in installed and "edit" in choice.get("capabilities", ())
                and installed[name]["size"] <= max_gb * 1e9):
            return name
    raise ModelUnavailable(f"No installed local model configured for {role} fits the resource profile")


class Ollama:
    def __init__(self, endpoint, timeout, context):
        url = urlsplit(endpoint)
        if (url.scheme != "http" or url.hostname not in {"127.0.0.1", "::1", "localhost"}
                or url.username or url.password or url.path not in ("", "/") or url.query or url.fragment):
            raise ValueError("Ollama endpoint must be local loopback HTTP")
        self.host = "127.0.0.1" if url.hostname == "localhost" else url.hostname
        self.port = url.port or 11434
        self.timeout, self.context = timeout, context

    def request(self, path, payload=None):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout if payload else 10)
        try:
            conn.request("POST" if payload is not None else "GET", path,
                         json.dumps(payload) if payload is not None else None,
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            body = json.loads(response.read(8 * 1024 * 1024))
            if response.status != 200 or not isinstance(body, dict):
                raise RuntimeError(f"Ollama returned HTTP {response.status}")
            return body
        finally:
            conn.close()

    def models(self):
        return {item["name"]: item for item in self.request("/api/tags").get("models", [])
                if item.get("name") and item.get("size", 0) > 0 and
                not item.get("remote_host") and not item.get("remote_model") and
                "cloud" not in item["name"].lower()}

    def generate(self, model, prompt, schema):
        start = time.monotonic()
        result = self.request("/api/generate", {
            "model": model, "prompt": prompt, "stream": False, "think": False,
            "format": schema, "keep_alive": "30s",
            "options": {"num_ctx": self.context, "num_predict": 1800, "temperature": 0}})
        if not result.get("done") or result.get("done_reason") == "length":
            raise ValueError("Ollama returned incomplete output")
        value = json.loads(result["response"])
        return value, {"model": model, "seconds": round(time.monotonic()-start, 2),
                       "prompt_tokens": result.get("prompt_eval_count"),
                       "output_tokens": result.get("eval_count"),
                       "load_seconds": round(result.get("load_duration", 0)/1e9, 2)}

    def unload(self, model):
        # Never unload a model that was already being used before this run.
        self.request("/api/generate", {"model": model, "stream": False, "keep_alive": 0})
